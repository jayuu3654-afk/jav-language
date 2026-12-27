"""AST-to-JAV-IR lowering pass for the native compilation pipeline."""

from __future__ import annotations

from dataclasses import dataclass

from compiler.ast_nodes import (
    AwaitExpr,
    BinaryExpr,
    CallExpr,
    DictExpr,
    ExpectStmt,
    Expr,
    ExprStmt,
    FailStmt,
    ForEachStmt,
    FunctionStmt,
    Identifier,
    IfStmt,
    ImportStmt,
    IndexExpr,
    ListExpr,
    LiteralExpr,
    MemberExpr,
    Program,
    RepeatStmt,
    ReturnStmt,
    SetStmt,
    ShowStmt,
    SkipStmt,
    Statement,
    StopStmt,
    TestStmt,
    TryStmt,
    UnaryExpr,
    WhileStmt,
)
from compiler.lexer import Lexer
from compiler.parser import Parser
from native.diagnostics import JavNativeCompileError
from native.ir.basic_blocks import BasicBlock
from native.ir.functions import IRFunction
from native.ir.instructions import IROp, IRInstr
from native.ir.module import IRModule
from native.ir.types import IRType, map_annotation_to_ir
from native.ir.values import IRSlot
from native.modules.module_graph import NativeModuleUnit
from native.modules.symbol_mangling import mangle_function_name
from native.stdlib import (
    NATIVE_STDLIB_CONSTANTS,
    NATIVE_STDLIB_FUNCTIONS,
    NativeStdlibFn,
    is_native_stdlib_module,
)


@dataclass
class _FnSig:
    name: str
    ir_name: str
    params: list[str]
    param_types: list[IRType]
    return_type: IRType
    stmt: FunctionStmt
    filename: str
    is_async: bool = False
    async_result_type: IRType = IRType.NONE
    async_result_dict_fields: dict[str, IRType] | None = None


@dataclass
class _LoopTargets:
    continue_label: str
    break_label: str


class ASTLowerer:
    """Lowers a supported JAV AST subset into verified, typed JAV IR."""

    def __init__(self, *, module_name: str, filename: str) -> None:
        self.module_name = module_name
        self.filename = filename
        self.ir_module = IRModule(name=module_name, filename=filename)
        self._fn_sigs: dict[str, _FnSig] = {}          # ir_name -> _FnSig
        self._local_fn_map: dict[str, str] = {}        # local fn name -> ir_name (per unit)
        self._module_exports: dict[str, dict[str, str]] = {}  # alias -> {fn_name: ir_name}
        self._module_globals: dict[str, tuple[str, IRType]] = {}  # local var -> (global_sym, IRType)
        self._imported_globals: dict[str, dict[str, tuple[str, IRType]]] = {}  # alias -> {var: (global_sym, IRType)}
        self._globals_seen: set[str] = set()
        self._stdlib_imports: dict[str, str] = {}      # alias -> stdlib module name
        self._list_elem_types: dict[str, IRType] = {}  # var_name -> element type
        self._dict_key_types: dict[str, IRType] = {}   # var_name -> key type
        self._dict_val_types: dict[str, IRType] = {}   # var_name -> fallback val type
        self._dict_field_types: dict[str, dict[str, IRType]] = {}  # var_name -> {str_key: val_type}
        self._slot_dict_fields: dict[int, dict[str, IRType]] = {}
        self._slot_dict_child_fields: dict[int, dict[str, dict[str, IRType]]] = {}
        self._slot_dict_val_type: dict[int, IRType] = {}
        self._slot_dict_key_type: dict[int, IRType] = {}
        self._slot_list_elem_type: dict[int, IRType] = {}
        self._slot_task_result_type: dict[int, IRType] = {}
        self._slot_task_dict_fields: dict[int, dict[str, IRType]] = {}
        self._var_task_result_type: dict[str, IRType] = {}
        self._var_task_dict_fields: dict[str, dict[str, IRType]] = {}
        self._async_task_slot: IRSlot | None = None
        self._async_ret_type: IRType = IRType.NONE
        self._async_resume_states: list[tuple[int, str]] = []
        self._async_pending_locals: dict[str, tuple[int, IRSlot]] = {}
        self._closure_sigs: dict[str, tuple[list[IRType], IRType]] = {}
        self._fn_return_closure_sig: dict[str, tuple[list[IRType], IRType]] = {}
        self._cell_vars: dict[str, tuple[IRSlot, IRType]] = {}  # var_name -> (cell_slot, inner_type)
        self._closure_counter: int = 0
        self._exc_targets: list[str] = []
        self._pending_type_hint: IRType | None = None
        self._cur_fn: IRFunction | None = None
        self._cur_blk: BasicBlock | None = None
        self._cur_fn_exc_blk: BasicBlock | None = None
        self._vars: dict[str, IRSlot] = {}
        self._loops: list[_LoopTargets] = []

    def lower(self, program: Program) -> IRModule:
        """Lower a single-file Program AST into an `IRModule`."""
        stdlib_imports: list[tuple[str, str]] = []
        for stmt in program.statements:
            if isinstance(stmt, ImportStmt) and not stmt.is_path and is_native_stdlib_module(stmt.target):
                stdlib_imports.append((stmt.alias or stmt.target, stmt.target))
        unit = NativeModuleUnit(
            alias=self.module_name,
            logical_name=self.module_name,
            path=None,  # type: ignore[arg-type]
            program=program,
            stdlib_imports=stdlib_imports,
        )
        return self.lower_units(unit, [unit])

    def lower_units(
        self,
        entry_unit: NativeModuleUnit,
        ordered_units: list[NativeModuleUnit],
    ) -> IRModule:
        """Lower a topologically ordered dependency graph into one merged `IRModule`."""
        unit_local_fns: dict[int, dict[str, str]] = {}
        unit_exports: dict[int, dict[str, str]] = {}
        unit_imports: dict[int, dict[str, dict[str, str]]] = {}
        unit_top_stmts: dict[int, list[Statement]] = {}
        unit_fn_stmts: dict[int, list[tuple[FunctionStmt, str]]] = {}

        # Pass 1: register function names and signatures across all units
        for unit in ordered_units:
            uid = id(unit)
            is_entry = unit is entry_unit
            top_stmts: list[Statement] = []
            fn_list: list[tuple[FunctionStmt, str]] = []
            local_map: dict[str, str] = {}
            exports: dict[str, str] = {}
            seen_names: set[str] = set()

            for stmt in unit.program.statements:
                if isinstance(stmt, FunctionStmt):
                    if stmt.name in seen_names:
                        raise JavNativeCompileError(
                            f"Duplicate function declaration '{stmt.name}' in module '{unit.logical_name}'.",
                            filename=str(unit.path) if unit.path else self.filename,
                            line=stmt.line,
                            column=stmt.column,
                        )
                    seen_names.add(stmt.name)
                    ir_name = stmt.name if is_entry else mangle_function_name(unit.logical_name, stmt.name)
                    local_map[stmt.name] = ir_name
                    exports[stmt.name] = ir_name
                    fn_list.append((stmt, ir_name))
                elif isinstance(stmt, TestStmt):
                    continue
                elif isinstance(stmt, ImportStmt):
                    continue
                else:
                    top_stmts.append(stmt)

            unit_local_fns[uid] = local_map
            unit_exports[uid] = exports
            unit_top_stmts[uid] = top_stmts
            unit_fn_stmts[uid] = fn_list

            imp_map: dict[str, dict[str, str]] = {}
            for alias, dep in unit.imports:
                imp_map[alias] = unit_exports.get(id(dep), {})
            unit_imports[uid] = imp_map

        # Infer signatures using call hints from all units
        all_stmts: list[Statement] = []
        for unit in ordered_units:
            uid = id(unit)
            all_stmts.extend(unit_top_stmts[uid])
            all_stmts.extend(fs for fs, _ in unit_fn_stmts[uid])
        call_hints = self._collect_call_arg_hints(all_stmts)

        for unit in ordered_units:
            uid = id(unit)
            fname = str(unit.path) if unit.path else self.filename
            for fn_stmt, ir_name in unit_fn_stmts[uid]:
                sig = self._infer_fn_sig(fn_stmt, call_hints, ir_name=ir_name, filename=fname)
                self._fn_sigs[ir_name] = sig

        # Refine return types per unit
        for unit in ordered_units:
            uid = id(unit)
            self._local_fn_map = unit_local_fns[uid]
            self._module_exports = unit_imports[uid]
            self._stdlib_imports = dict(unit.stdlib_imports)
            for fn_stmt, ir_name in unit_fn_stmts[uid]:
                sig = self._fn_sigs[ir_name]
                if fn_stmt.is_async:
                    sig.is_async = True
                    res_t = map_annotation_to_ir(fn_stmt.return_type) if fn_stmt.return_type else None
                    if res_t is None:
                        res_t = self._infer_return_type(fn_stmt, sig)
                    sig.async_result_type = res_t
                    sig.return_type = IRType.TASK
                elif fn_stmt.return_type is None:
                    sig.return_type = self._infer_return_type(fn_stmt, sig)

        # Pre-register top-level variables in dependency modules as real shared `.bss` globals
        unit_global_maps: dict[int, dict[str, tuple[str, IRType]]] = {}
        for unit in ordered_units:
            uid = id(unit)
            if unit is entry_unit:
                unit_global_maps[uid] = {}
                continue
            gmap: dict[str, tuple[str, IRType]] = {}
            for st in unit_top_stmts[uid]:
                if isinstance(st, SetStmt) and isinstance(st.target, Identifier):
                    vname = st.target.name
                    if vname in gmap:
                        continue
                    ann_t = map_annotation_to_ir(st.type_annotation) if st.type_annotation else None
                    gt = ann_t or self._quick_expr_type(st.value) or IRType.I64
                    gsym = mangle_function_name(unit.logical_name, f"glob_{vname}")
                    gmap[vname] = (gsym, gt)
                    if gsym not in self._globals_seen:
                        self._globals_seen.add(gsym)
                        self.ir_module.globals.append((gsym, gt))
            unit_global_maps[uid] = gmap

        # Pass 2: lower dependency functions and optional dependency init functions
        init_fn_names: list[str] = []
        for unit in ordered_units:
            if unit is entry_unit:
                continue
            uid = id(unit)
            self.filename = str(unit.path) if unit.path else self.filename
            self._local_fn_map = unit_local_fns[uid]
            self._module_exports = unit_imports[uid]
            self._module_globals = unit_global_maps[uid]
            self._imported_globals = {alias: unit_global_maps.get(id(dep), {}) for alias, dep in unit.imports}
            self._stdlib_imports = dict(unit.stdlib_imports)
            for fn_stmt, ir_name in unit_fn_stmts[uid]:
                self._lower_function(fn_stmt, self._fn_sigs[ir_name])
            if unit_top_stmts[uid]:
                init_name = mangle_function_name(unit.logical_name, "__init")
                init_fn = IRFunction(
                    name=init_name,
                    params=[],
                    return_type=IRType.I64,
                    is_entry=False,
                    filename=self.filename,
                    line=1,
                )
                self.ir_module.functions.append(init_fn)
                self._cur_fn = init_fn
                self._cur_blk = init_fn.new_block("entry")
                self._reset_fn_state()
                for stmt in unit_top_stmts[uid]:
                    if self._cur_blk.is_terminated:
                        break
                    self._lower_stmt(stmt)
                if not self._cur_blk.is_terminated:
                    zero = self._emit_const(IRType.I64, 0, line=1, col=1)
                    self._emit(IRInstr(op=IROp.RET, args=(zero.index,), ir_type=IRType.I64, line=1, column=1))
                self._fn_sigs[init_name] = _FnSig(
                    name="__init",
                    ir_name=init_name,
                    params=[],
                    param_types=[],
                    return_type=IRType.I64,
                    stmt=FunctionStmt(name="__init", params=[], body=[], line=1, column=1),
                    filename=self.filename,
                )
                init_fn_names.append(init_name)

        # Pass 3: lower entry module functions and `__jav_main`
        euid = id(entry_unit)
        self.filename = str(entry_unit.path) if entry_unit.path else self.filename
        self._local_fn_map = unit_local_fns[euid]
        self._module_exports = unit_imports[euid]
        self._module_globals = {}
        self._imported_globals = {alias: unit_global_maps.get(id(dep), {}) for alias, dep in entry_unit.imports}
        self._stdlib_imports = dict(entry_unit.stdlib_imports)
        for fn_stmt, ir_name in unit_fn_stmts[euid]:
            self._lower_function(fn_stmt, self._fn_sigs[ir_name])

        entry_fn = IRFunction(
            name="__jav_main",
            params=[],
            return_type=IRType.I64,
            is_entry=True,
            filename=self.filename,
            line=1,
        )
        self.ir_module.functions.append(entry_fn)
        self._cur_fn = entry_fn
        self._cur_blk = entry_fn.new_block("entry")
        self._reset_fn_state()

        # Run dependency module initializers in topological order
        for init_name in init_fn_names:
            tmp = entry_fn.new_slot("__mod_init", IRType.I64)
            self._emit(IRInstr(op=IROp.CALL, dst=tmp.index, extra=init_name, ir_type=IRType.I64, line=1, column=1))

        for stmt in unit_top_stmts[euid]:
            if self._cur_blk.is_terminated:
                break
            self._lower_stmt(stmt)

        if not self._cur_blk.is_terminated:
            zero = self._emit_const(IRType.I64, 0, line=1, col=1)
            self._emit(IRInstr(op=IROp.RET, args=(zero.index,), ir_type=IRType.I64, line=1, column=1))

        return self.ir_module

    def _reset_fn_state(self) -> None:
        self._vars = {}
        self._list_elem_types = {}
        self._dict_key_types = {}
        self._dict_val_types = {}
        self._dict_field_types = {}
        self._slot_dict_fields = {}
        self._slot_dict_child_fields = {}
        self._slot_dict_val_type = {}
        self._slot_dict_key_type = {}
        self._slot_list_elem_type = {}
        self._slot_task_result_type = {}
        self._slot_task_dict_fields = {}
        self._var_task_result_type = {}
        self._var_task_dict_fields = {}
        self._async_task_slot = None
        self._async_ret_type = IRType.NONE
        self._async_resume_states = []
        self._closure_sigs = {}
        self._cell_vars = {}
        self._exc_targets = []
        self._cur_fn_exc_blk = None
        self._pending_type_hint = None
        self._loops = []

    # ------------------------------------------------------------------
    # Signature & lightweight type inference
    # ------------------------------------------------------------------

    def _collect_call_arg_hints(self, stmts: list[Statement]) -> dict[str, list[IRType]]:
        hints: dict[str, list[IRType]] = {}

        def _visit_expr(e: Expr) -> None:
            if isinstance(e, CallExpr) and isinstance(e.callee, Identifier):
                inferred = [self._quick_expr_type(a) for a in e.arguments]
                if e.callee.name not in hints and all(t is not None for t in inferred):
                    hints[e.callee.name] = [t for t in inferred if t is not None]
            if isinstance(e, BinaryExpr):
                _visit_expr(e.left)
                _visit_expr(e.right)
            elif isinstance(e, UnaryExpr):
                _visit_expr(e.operand)
            elif isinstance(e, CallExpr):
                for a in e.arguments:
                    _visit_expr(a)
            elif isinstance(e, ListExpr):
                for el in e.elements:
                    _visit_expr(el)

        def _visit_stmt(s: Statement) -> None:
            if isinstance(s, ShowStmt):
                for e in s.expressions:
                    _visit_expr(e)
            elif isinstance(s, SetStmt):
                _visit_expr(s.value)
            elif isinstance(s, IfStmt):
                _visit_expr(s.condition)
                for b in s.then_body:
                    _visit_stmt(b)
                for eb in s.elif_branches:
                    _visit_expr(eb.condition)
                    for b in eb.body:
                        _visit_stmt(b)
                for b in s.else_body:
                    _visit_stmt(b)
            elif isinstance(s, (RepeatStmt, WhileStmt, ForEachStmt, FunctionStmt)):
                for b in s.body:
                    _visit_stmt(b)
            elif isinstance(s, ReturnStmt) and s.value is not None:
                _visit_expr(s.value)
            elif isinstance(s, ExprStmt):
                _visit_expr(s.expression)

        for st in stmts:
            _visit_stmt(st)
        return hints

    def _quick_expr_type(self, e: Expr) -> IRType | None:
        if isinstance(e, LiteralExpr):
            v = e.value
            if v is None:
                return IRType.NONE
            if isinstance(v, bool):
                return IRType.BOOL
            if isinstance(v, float):
                return IRType.F64
            if isinstance(v, int):
                return IRType.I64
            if isinstance(v, str):
                return IRType.STR
        if isinstance(e, ListExpr):
            return IRType.LIST
        if isinstance(e, DictExpr):
            return IRType.DICT
        if isinstance(e, UnaryExpr) and e.operator == "not":
            return IRType.BOOL
        if isinstance(e, UnaryExpr) and e.operator == "-":
            return self._quick_expr_type(e.operand)
        if isinstance(e, BinaryExpr):
            if e.operator in ("==", "!=", "<", "<=", ">", ">=", "and", "or", "contains", "in", "not_in"):
                return IRType.BOOL
            if e.operator == "/":
                return IRType.F64
            lt = self._quick_expr_type(e.left)
            rt = self._quick_expr_type(e.right)
            if e.operator == "+" and (lt == IRType.STR or rt == IRType.STR):
                return IRType.STR
            if e.operator == "*" and (lt == IRType.STR or rt == IRType.STR):
                return IRType.STR
            if lt == IRType.F64 or rt == IRType.F64:
                return IRType.F64
            if lt == IRType.I64 and rt == IRType.I64:
                return IRType.I64
        return None

    def _infer_fn_sig(
        self,
        fn_stmt: FunctionStmt,
        call_hints: dict[str, list[IRType]],
        *,
        ir_name: str,
        filename: str,
    ) -> _FnSig:
        param_types: list[IRType] = []
        hint_list = call_hints.get(fn_stmt.name, [])
        for idx, pname in enumerate(fn_stmt.params):
            ann = (fn_stmt.param_types or {}).get(pname)
            if ann is not None:
                ir_t = map_annotation_to_ir(ann)
                if ir_t is None:
                    self.filename = filename
                    self._unsupported(f"type annotation '{ann}' on parameter '{pname}'", fn_stmt.line, fn_stmt.column)
                param_types.append(ir_t)
            elif idx < len(hint_list):
                param_types.append(hint_list[idx])
            else:
                # Safe default for untyped numeric helper functions (e.g. `function fib(n)`)
                param_types.append(IRType.I64)

        if fn_stmt.return_type is not None:
            ret_t = map_annotation_to_ir(fn_stmt.return_type)
            if ret_t is None:
                self.filename = filename
                self._unsupported(f"return type annotation '{fn_stmt.return_type}'", fn_stmt.line, fn_stmt.column)
        else:
            ret_t = IRType.NONE

        return _FnSig(
            name=fn_stmt.name,
            ir_name=ir_name,
            params=list(fn_stmt.params),
            param_types=param_types,
            return_type=ret_t,
            stmt=fn_stmt,
            filename=filename,
        )

    def _infer_return_type(self, fn_stmt: FunctionStmt, sig: _FnSig) -> IRType:
        env = dict(zip(sig.params, sig.param_types))

        def _quick(e: Expr) -> IRType | None:
            if isinstance(e, Identifier):
                return env.get(e.name)
            if isinstance(e, LiteralExpr):
                return self._quick_expr_type(e)
            if isinstance(e, DictExpr):
                return IRType.DICT
            if isinstance(e, ListExpr):
                return IRType.LIST
            if isinstance(e, MemberExpr) and isinstance(e.target, Identifier):
                mod_name = self._stdlib_imports.get(e.target.name)
                if mod_name and e.name in NATIVE_STDLIB_CONSTANTS.get(mod_name, {}):
                    return NATIVE_STDLIB_CONSTANTS[mod_name][e.name][0]
            if isinstance(e, BinaryExpr):
                if e.operator in ("==", "!=", "<", "<=", ">", ">=", "and", "or", "contains", "in", "not_in"):
                    return IRType.BOOL
                if e.operator == "/":
                    return IRType.F64
                lt, rt = _quick(e.left), _quick(e.right)
                if e.operator == "+" and (lt == IRType.STR or rt == IRType.STR):
                    return IRType.STR
                if lt == IRType.F64 or rt == IRType.F64:
                    return IRType.F64
                if lt == IRType.I64 and rt == IRType.I64:
                    return IRType.I64
            if isinstance(e, CallExpr) and isinstance(e.callee, Identifier):
                if e.callee.name == fn_stmt.name:
                    return None
                if e.callee.name in ("keys_of", "values_of"):
                    return IRType.LIST
                if e.callee.name == "has_key":
                    return IRType.BOOL
                target_ir = self._local_fn_map.get(e.callee.name)
                if target_ir and target_ir in self._fn_sigs:
                    return self._fn_sigs[target_ir].return_type
            if isinstance(e, CallExpr) and isinstance(e.callee, MemberExpr) and isinstance(e.callee.target, Identifier):
                mod_name = self._stdlib_imports.get(e.callee.target.name)
                if mod_name and e.callee.name in NATIVE_STDLIB_FUNCTIONS.get(mod_name, {}):
                    return NATIVE_STDLIB_FUNCTIONS[mod_name][e.callee.name].return_type
                exp = self._module_exports.get(e.callee.target.name)
                if exp and e.callee.name in exp:
                    target_ir = exp[e.callee.name]
                    if target_ir in self._fn_sigs:
                        return self._fn_sigs[target_ir].return_type
            return self._quick_expr_type(e)

        found: set[IRType] = set()

        def _scan(body: list[Statement]) -> None:
            for s in body:
                if isinstance(s, FunctionStmt):
                    env[s.name] = IRType.CLOSURE
                elif isinstance(s, SetStmt) and isinstance(s.target, Identifier):
                    t = map_annotation_to_ir(s.type_annotation) if s.type_annotation else _quick(s.value)
                    if t is not None:
                        env[s.target.name] = t
                elif isinstance(s, ReturnStmt):
                    if s.value is None:
                        found.add(IRType.NONE)
                    else:
                        rt = _quick(s.value)
                        if rt is not None:
                            found.add(rt)
                elif isinstance(s, IfStmt):
                    _scan(s.then_body)
                    for eb in s.elif_branches:
                        _scan(eb.body)
                    _scan(s.else_body)
                elif isinstance(s, (RepeatStmt, WhileStmt, ForEachStmt)):
                    _scan(s.body)
                elif isinstance(s, TryStmt):
                    _scan(s.try_body)
                    _scan(s.catch_body)

        _scan(fn_stmt.body)
        if not found:
            return IRType.NONE
        if len(found) == 1:
            return next(iter(found))
        if found <= {IRType.I64, IRType.F64}:
            return IRType.F64
        if IRType.STR in found:
            return IRType.STR
        return next(iter(found))

    # ------------------------------------------------------------------
    # Function & statement lowering
    # ------------------------------------------------------------------

    def _lower_function(self, fn_stmt: FunctionStmt, sig: _FnSig) -> None:
        if sig.is_async:
            self._lower_async_function(fn_stmt, sig)
            return
        fn = IRFunction(
            name=sig.ir_name,
            return_type=sig.return_type,
            filename=sig.filename,
            line=fn_stmt.line,
        )
        self.ir_module.functions.append(fn)
        self._cur_fn = fn
        self._cur_blk = fn.new_block("entry")
        self._reset_fn_state()

        for pname, ptype in zip(sig.params, sig.param_types):
            slot = fn.new_slot(pname, ptype)
            fn.params.append(slot)
            self._vars[pname] = slot

        for stmt in fn_stmt.body:
            if self._cur_blk.is_terminated:
                break
            self._lower_stmt(stmt)

        if not self._cur_blk.is_terminated:
            ret_slot = self._emit_default_ret_val(sig.return_type, fn_stmt.line, fn_stmt.column)
            self._emit(IRInstr(op=IROp.RET, args=(ret_slot.index,), ir_type=sig.return_type, line=fn_stmt.line, column=fn_stmt.column))

        # Finalize lazy exception-exit block (ARC automatically releases all owned locals before RET)
        if self._cur_fn_exc_blk is not None:
            self._cur_blk = self._cur_fn_exc_blk
            if not self._cur_blk.is_terminated:
                ret_slot = self._emit_default_ret_val(sig.return_type, fn_stmt.line, fn_stmt.column)
                self._emit(IRInstr(op=IROp.RET, args=(ret_slot.index,), ir_type=sig.return_type, line=fn_stmt.line, column=fn_stmt.column))
            self._cur_fn_exc_blk = None

    def _collect_local_var_names(self, stmts: list[Statement], initial: list[str]) -> list[str]:
        names: list[str] = list(initial)
        seen = set(names)

        def _add(n: str) -> None:
            if n not in seen:
                seen.add(n)
                names.append(n)

        def _walk(body: list[Statement]) -> None:
            for s in body:
                if isinstance(s, SetStmt) and isinstance(s.target, Identifier):
                    _add(s.target.name)
                elif isinstance(s, ForEachStmt):
                    _add(s.variable)
                    _walk(s.body)
                elif isinstance(s, IfStmt):
                    _walk(s.then_body)
                    for eb in s.elif_branches:
                        _walk(eb.body)
                    if s.else_body:
                        _walk(s.else_body)
                elif isinstance(s, (RepeatStmt, WhileStmt)):
                    _walk(s.body)
                elif isinstance(s, TryStmt):
                    _walk(s.try_body)
                    if s.error_name:
                        _add(s.error_name)
                    _walk(s.catch_body)

        _walk(stmts)
        return names

    def _lower_async_function(self, fn_stmt: FunctionStmt, sig: _FnSig) -> None:
        """Lower a parameterized `async function` into a cooperative state machine.

        Produces:
        1. Step fn `__jav_async_step_<ir_name>(task) -> i64` (0=yield, 1=done),
           storing all parameters & locals in GC-tracked `JavCell` slots inside
           `task->frame` so state survives `await` suspension cleanly with zero
           stack switching, zero blocking, and full ASan/LSan safety.
        2. Launcher `<ir_name>(params...) -> task`, creating the frame, boxing
           arguments into cells, and calling `jav_rt_async_task_new`.
        """
        step_name = f"__jav_async_step_{sig.ir_name}"
        all_names = self._collect_local_var_names(fn_stmt.body, list(sig.params))
        param_idx_map = {p: i for i, p in enumerate(sig.params)}
        env_len = len(all_names)

        # Pre-infer cell inner types for parameters; locals default to NONE and update on SetStmt
        cell_types: dict[str, IRType] = {}
        for pname, ptype in zip(sig.params, sig.param_types):
            cell_types[pname] = ptype

        # 1. Step function
        step_fn = IRFunction(
            name=step_name,
            return_type=IRType.I64,
            filename=sig.filename,
            line=fn_stmt.line,
        )
        self.ir_module.functions.append(step_fn)
        self._cur_fn = step_fn
        entry_blk = step_fn.new_block("entry")
        self._cur_blk = entry_blk
        self._reset_fn_state()

        task_param = step_fn.new_slot("__task", IRType.TASK)
        step_fn.params.append(task_param)
        self._async_task_slot = task_param
        self._async_ret_type = sig.async_result_type
        self._async_resume_states = []

        state_slot = step_fn.new_slot("__state", IRType.I64)
        self._emit(
            IRInstr(
                op=IROp.TASK_STATE_GET,
                dst=state_slot.index,
                args=(task_param.index,),
                arg_types=(IRType.TASK,),
                ir_type=IRType.I64,
                line=fn_stmt.line,
                column=fn_stmt.column,
            )
        )
        frame_slot = step_fn.new_slot("__frame", IRType.CLOSURE)
        self._emit(
            IRInstr(
                op=IROp.TASK_FRAME_GET,
                dst=frame_slot.index,
                args=(task_param.index,),
                arg_types=(IRType.TASK,),
                ir_type=IRType.CLOSURE,
                line=fn_stmt.line,
                column=fn_stmt.column,
            )
        )
        for idx, vname in enumerate(all_names):
            cslot = step_fn.new_slot(f"__cell_{vname}", IRType.CELL)
            self._emit(
                IRInstr(
                    op=IROp.CLOSURE_GET_ENV,
                    dst=cslot.index,
                    args=(frame_slot.index,),
                    arg_types=(IRType.CLOSURE,),
                    extra=idx,
                    ir_type=IRType.CELL,
                    line=fn_stmt.line,
                    column=fn_stmt.column,
                )
            )
            self._cell_vars[vname] = (cslot, cell_types.get(vname, IRType.NONE))

        # Entry jumps into `dispatch` (filled after body lowering knows all resume labels)
        dispatch_blk = step_fn.new_block("async_dispatch")
        body_start_blk = step_fn.new_block("async_state_0")
        self._emit(IRInstr(op=IROp.JUMP, extra=dispatch_blk.label, line=fn_stmt.line, column=fn_stmt.column))

        # Lower body starting at state 0
        self._cur_blk = body_start_blk
        for stmt in fn_stmt.body:
            if self._cur_blk.is_terminated:
                break
            self._lower_stmt(stmt)

        if not self._cur_blk.is_terminated:
            def_ret = self._emit_default_ret_val(sig.async_result_type, fn_stmt.line, fn_stmt.column)
            self._emit(
                IRInstr(
                    op=IROp.TASK_COMPLETE,
                    args=(task_param.index, def_ret.index),
                    arg_types=(IRType.TASK, def_ret.ir_type),
                    line=fn_stmt.line,
                    column=fn_stmt.column,
                )
            )
            one = self._emit_const(IRType.I64, 1, line=fn_stmt.line, col=fn_stmt.column)
            self._emit(IRInstr(op=IROp.RET, args=(one.index,), ir_type=IRType.I64, line=fn_stmt.line, column=fn_stmt.column))

        # Exception exit block fails the task cleanly instead of crashing the process
        if self._cur_fn_exc_blk is not None:
            self._cur_blk = self._cur_fn_exc_blk
            if not self._cur_blk.is_terminated:
                self._emit(
                    IRInstr(
                        op=IROp.TASK_FAIL_EXC,
                        args=(task_param.index,),
                        arg_types=(IRType.TASK,),
                        line=fn_stmt.line,
                        column=fn_stmt.column,
                    )
                )
                one = self._emit_const(IRType.I64, 1, line=fn_stmt.line, col=fn_stmt.column)
                self._emit(IRInstr(op=IROp.RET, args=(one.index,), ir_type=IRType.I64, line=fn_stmt.line, column=fn_stmt.column))
            self._cur_fn_exc_blk = None

        # Patch `dispatch_blk`: state 0 -> body_start_blk, state k -> resume_k
        resume_list = list(self._async_resume_states)
        self._cur_blk = dispatch_blk
        cases: list[tuple[int, str]] = [(0, body_start_blk.label), *resume_list]
        for idx, (st_val, lbl) in enumerate(cases):
            st_const = self._emit_const(IRType.I64, st_val, line=fn_stmt.line, col=fn_stmt.column)
            cmp_s = step_fn.new_slot("__st_cmp", IRType.BOOL)
            self._emit(
                IRInstr(
                    op=IROp.CMP_I64,
                    dst=cmp_s.index,
                    args=(state_slot.index, st_const.index),
                    extra="==",
                    ir_type=IRType.BOOL,
                    line=fn_stmt.line,
                    column=fn_stmt.column,
                )
            )
            if idx + 1 < len(cases):
                nxt_blk = step_fn.new_block(f"async_disp_{idx + 1}")
                self._emit(IRInstr(op=IROp.BRANCH, args=(cmp_s.index,), extra=(lbl, nxt_blk.label), line=fn_stmt.line, column=fn_stmt.column))
                self._cur_blk = nxt_blk
            else:
                done_blk = step_fn.new_block("async_disp_done")
                self._emit(IRInstr(op=IROp.BRANCH, args=(cmp_s.index,), extra=(lbl, done_blk.label), line=fn_stmt.line, column=fn_stmt.column))
                self._cur_blk = done_blk
                one = self._emit_const(IRType.I64, 1, line=fn_stmt.line, col=fn_stmt.column)
                self._emit(IRInstr(op=IROp.RET, args=(one.index,), ir_type=IRType.I64, line=fn_stmt.line, column=fn_stmt.column))

        # Capture inferred return dict fields for callers of `async function`
        if sig.async_result_type == IRType.DICT:
            for s_node in fn_stmt.body:
                if isinstance(s_node, ReturnStmt) and isinstance(s_node.value, Identifier):
                    if s_node.value.name in self._dict_field_types:
                        sig.async_result_dict_fields = dict(self._dict_field_types[s_node.value.name])
                        break

        # 2. Launcher function `<ir_name>(params...) -> task`
        launch_fn = IRFunction(
            name=sig.ir_name,
            return_type=IRType.TASK,
            filename=sig.filename,
            line=fn_stmt.line,
        )
        self.ir_module.functions.append(launch_fn)
        self._cur_fn = launch_fn
        self._cur_blk = launch_fn.new_block("entry")
        self._reset_fn_state()

        p_slots: list[IRSlot] = []
        for pname, ptype in zip(sig.params, sig.param_types):
            ps = launch_fn.new_slot(pname, ptype)
            launch_fn.params.append(ps)
            p_slots.append(ps)

        frame_new = launch_fn.new_slot("__async_frame", IRType.CLOSURE)
        self._emit(
            IRInstr(
                op=IROp.CLOSURE_NEW,
                dst=frame_new.index,
                extra=(step_name, env_len),
                ir_type=IRType.CLOSURE,
                line=fn_stmt.line,
                column=fn_stmt.column,
            )
        )
        for idx, vname in enumerate(all_names):
            c_new = launch_fn.new_slot(f"__init_cell_{vname}", IRType.CELL)
            if vname in param_idx_map:
                init_val = p_slots[param_idx_map[vname]]
            else:
                init_val = self._emit_const(IRType.NONE, None, line=fn_stmt.line, col=fn_stmt.column)
            self._emit(
                IRInstr(
                    op=IROp.CELL_NEW,
                    dst=c_new.index,
                    args=(init_val.index,),
                    arg_types=(init_val.ir_type,),
                    ir_type=IRType.CELL,
                    line=fn_stmt.line,
                    column=fn_stmt.column,
                )
            )
            self._emit(
                IRInstr(
                    op=IROp.CLOSURE_SET_ENV,
                    args=(frame_new.index, c_new.index),
                    arg_types=(IRType.CLOSURE, IRType.CELL),
                    extra=idx,
                    line=fn_stmt.line,
                    column=fn_stmt.column,
                )
            )

        task_out = launch_fn.new_slot("__async_task", IRType.TASK)
        self._emit(
            IRInstr(
                op=IROp.ASYNC_TASK_NEW,
                dst=task_out.index,
                args=(frame_new.index,),
                arg_types=(IRType.CLOSURE,),
                extra=step_name,
                ir_type=IRType.TASK,
                line=fn_stmt.line,
                column=fn_stmt.column,
            )
        )
        self._emit(IRInstr(op=IROp.RET, args=(task_out.index,), ir_type=IRType.TASK, line=fn_stmt.line, column=fn_stmt.column))

    def _emit_default_ret_val(self, ret_type: IRType, line: int, col: int) -> IRSlot:
        if ret_type == IRType.F64:
            return self._emit_const(IRType.F64, 0.0, line=line, col=col)
        if ret_type == IRType.I64:
            return self._emit_const(IRType.I64, 0, line=line, col=col)
        if ret_type == IRType.STR:
            return self._emit_const(IRType.STR, "", line=line, col=col)
        if ret_type == IRType.BOOL:
            return self._emit_const(IRType.BOOL, False, line=line, col=col)
        return self._emit_const(IRType.NONE, None, line=line, col=col)

    def _get_exc_target(self) -> str | None:
        if self._exc_targets:
            return self._exc_targets[-1]
        if self._cur_fn is not None and not self._cur_fn.is_entry:
            if self._cur_fn_exc_blk is None:
                self._cur_fn_exc_blk = self._cur_fn.new_block("exc_exit")
            return self._cur_fn_exc_blk.label
        return None

    def _emit_exc_check(self, line: int, col: int) -> None:
        target = self._get_exc_target()
        if target is not None:
            self._emit(IRInstr(op=IROp.CHECK_EXC, extra=target, line=line, column=col))

    def _lower_stmt(self, stmt: Statement) -> None:
        line, col = stmt.line, stmt.column

        if isinstance(stmt, ShowStmt):
            for idx, expr in enumerate(stmt.expressions):
                if idx > 0:
                    self._emit(IRInstr(op=IROp.SHOW_SEP, line=line, column=col))
                val = self._lower_expr(expr)
                self._emit(IRInstr(op=IROp.SHOW_ITEM, args=(val.index,), arg_types=(val.ir_type,), line=line, column=col))
            self._emit(IRInstr(op=IROp.SHOW_NL, line=line, column=col))
            return

        if isinstance(stmt, SetStmt):
            prev_hint = self._pending_type_hint
            self._pending_type_hint = map_annotation_to_ir(stmt.type_annotation) if stmt.type_annotation else None
            try:
                val_slot = self._lower_expr(stmt.value)
            finally:
                self._pending_type_hint = prev_hint
            if isinstance(stmt.target, Identifier):
                name = stmt.target.name
                if stmt.type_annotation is not None:
                    expected = map_annotation_to_ir(stmt.type_annotation)
                    if expected is None:
                        self._unsupported(f"type annotation '{stmt.type_annotation}'", line, col)
                    if val_slot.ir_type != expected:
                        if expected == IRType.F64 and val_slot.ir_type == IRType.I64:
                            val_slot = self._cast_to_f64(val_slot, line, col)
                        else:
                            raise JavNativeCompileError(
                                f"Type mismatch for variable '{name}': expected {expected.value}, got {val_slot.ir_type.value}.",
                                filename=self.filename,
                                line=line,
                                column=col,
                                suggestion="Fix the assigned value type (JAV does not silently coerce annotated variables).",
                            )
                # Mutate shared closure cell when variable is captured (or async frame cell)!
                if name in self._cell_vars:
                    cell_slot, inner_t = self._cell_vars[name]
                    if self._async_task_slot is not None and inner_t == IRType.NONE:
                        # First assignment to an async-frame local specializes its tracked IR type
                        inner_t = val_slot.ir_type
                        self._cell_vars[name] = (cell_slot, inner_t)
                    elif inner_t == IRType.F64 and val_slot.ir_type == IRType.I64:
                        val_slot = self._cast_to_f64(val_slot, line, col)
                    elif self._async_task_slot is not None and val_slot.ir_type != inner_t:
                        self._cell_vars[name] = (cell_slot, val_slot.ir_type)
                    self._emit(
                        IRInstr(
                            op=IROp.CELL_SET,
                            args=(cell_slot.index, val_slot.index),
                            arg_types=(IRType.CELL, val_slot.ir_type),
                            line=line,
                            column=col,
                        )
                    )
                    if val_slot.ir_type == IRType.DICT:
                        self._dict_field_types[name] = dict(self._slot_dict_fields.get(val_slot.index, {}))
                    elif val_slot.ir_type == IRType.LIST and val_slot.index in self._slot_list_elem_type:
                        self._list_elem_types[name] = self._slot_list_elem_type[val_slot.index]
                    elif val_slot.ir_type == IRType.TASK and val_slot.index in self._slot_task_result_type:
                        self._var_task_result_type[name] = self._slot_task_result_type[val_slot.index]
                        if val_slot.index in self._slot_task_dict_fields:
                            self._var_task_dict_fields[name] = dict(self._slot_task_dict_fields[val_slot.index])
                    return
                # Write to module-level shared `.bss` global inside a dependency module's `__init`
                if (
                    name in self._module_globals
                    and self._cur_fn is not None
                    and self._cur_fn.name.endswith("___init")
                ):
                    gsym, gt = self._module_globals[name]
                    if gt == IRType.F64 and val_slot.ir_type == IRType.I64:
                        val_slot = self._cast_to_f64(val_slot, line, col)
                    self._emit(
                        IRInstr(
                            op=IROp.GLOBAL_SET,
                            args=(val_slot.index,),
                            arg_types=(gt,),
                            extra=gsym,
                            line=line,
                            column=col,
                        )
                    )
                    return
                existing = self._vars.get(name)
                if existing is not None and existing.ir_type == val_slot.ir_type:
                    self._emit(IRInstr(op=IROp.COPY, dst=existing.index, args=(val_slot.index,), ir_type=existing.ir_type, line=line, column=col))
                    target_slot = existing
                else:
                    slot = self._cur_fn.new_slot(name, val_slot.ir_type)  # type: ignore[union-attr]
                    self._emit(IRInstr(op=IROp.COPY, dst=slot.index, args=(val_slot.index,), ir_type=slot.ir_type, line=line, column=col))
                    self._vars[name] = slot
                    target_slot = slot
                # Propagate closure signature when assigning a returned or aliased closure
                if val_slot.ir_type == IRType.CLOSURE:
                    if isinstance(stmt.value, Identifier) and stmt.value.name in self._closure_sigs:
                        self._closure_sigs[name] = self._closure_sigs[stmt.value.name]
                    elif isinstance(stmt.value, CallExpr) and isinstance(stmt.value.callee, Identifier):
                        tgt_ir = self._local_fn_map.get(stmt.value.callee.name)
                        if tgt_ir and tgt_ir in self._fn_return_closure_sig:
                            self._closure_sigs[name] = self._fn_return_closure_sig[tgt_ir]
                if isinstance(stmt.value, ListExpr) and stmt.value.elements:
                    et = self._quick_expr_type(stmt.value.elements[0])
                    if et is not None:
                        self._list_elem_types[name] = et
                        self._slot_list_elem_type[target_slot.index] = et
                elif val_slot.index in self._slot_list_elem_type:
                    self._list_elem_types[name] = self._slot_list_elem_type[val_slot.index]
                    self._slot_list_elem_type[target_slot.index] = self._slot_list_elem_type[val_slot.index]
                if val_slot.ir_type == IRType.TASK and val_slot.index in self._slot_task_result_type:
                    self._slot_task_result_type[target_slot.index] = self._slot_task_result_type[val_slot.index]
                    if val_slot.index in self._slot_task_dict_fields:
                        self._slot_task_dict_fields[target_slot.index] = dict(self._slot_task_dict_fields[val_slot.index])
                if val_slot.ir_type == IRType.DICT:
                    fields = dict(self._slot_dict_fields.get(val_slot.index, {}))
                    self._dict_field_types[name] = fields
                    self._slot_dict_fields[target_slot.index] = fields
                    if val_slot.index in self._slot_dict_child_fields:
                        self._slot_dict_child_fields[target_slot.index] = dict(self._slot_dict_child_fields[val_slot.index])
                    if val_slot.index in self._slot_dict_val_type:
                        self._dict_val_types[name] = self._slot_dict_val_type[val_slot.index]
                        self._slot_dict_val_type[target_slot.index] = self._slot_dict_val_type[val_slot.index]
                    if val_slot.index in self._slot_dict_key_type:
                        self._dict_key_types[name] = self._slot_dict_key_type[val_slot.index]
                        self._slot_dict_key_type[target_slot.index] = self._slot_dict_key_type[val_slot.index]
                return

            if isinstance(stmt.target, IndexExpr):
                container = self._lower_expr(stmt.target.target)
                idx_slot = self._lower_expr(stmt.target.index)
                if container.ir_type == IRType.DICT:
                    self._validate_dict_key_type(idx_slot.ir_type, stmt.target.index.line, stmt.target.index.column)
                    self._emit(
                        IRInstr(
                            op=IROp.DICT_SET,
                            args=(container.index, idx_slot.index, val_slot.index),
                            arg_types=(IRType.DICT, idx_slot.ir_type, val_slot.ir_type),
                            extra=self.filename,
                            line=line,
                            column=col,
                        )
                    )
                    self._record_dict_write(stmt.target.target, container.index, idx_slot.ir_type, stmt.target.index, val_slot.ir_type)
                    return
                if container.ir_type != IRType.LIST:
                    self._unsupported("index assignment on non-list/non-dict", line, col)
                if idx_slot.ir_type != IRType.I64:
                    raise JavNativeCompileError(
                        "List index must be an integer.",
                        filename=self.filename,
                        line=line,
                        column=col,
                    )
                self._emit(
                    IRInstr(
                        op=IROp.LIST_SET,
                        args=(container.index, idx_slot.index, val_slot.index),
                        arg_types=(IRType.LIST, IRType.I64, val_slot.ir_type),
                        extra=self.filename,
                        line=line,
                        column=col,
                    )
                )
                return

            if isinstance(stmt.target, MemberExpr):
                # Explicit cross-module mutable global write: `set mod.count to ...`
                if isinstance(stmt.target.target, Identifier):
                    imp_globs = self._imported_globals.get(stmt.target.target.name)
                    if imp_globs and stmt.target.name in imp_globs:
                        gsym, gt = imp_globs[stmt.target.name]
                        if gt == IRType.F64 and val_slot.ir_type == IRType.I64:
                            val_slot = self._cast_to_f64(val_slot, line, col)
                        self._emit(
                            IRInstr(
                                op=IROp.GLOBAL_SET,
                                args=(val_slot.index,),
                                arg_types=(gt,),
                                extra=gsym,
                                line=line,
                                column=col,
                            )
                        )
                        return
                container = self._lower_expr(stmt.target.target)
                if container.ir_type != IRType.DICT:
                    self._unsupported("member assignment on non-dictionary", line, col)
                key_slot = self._emit_const(IRType.STR, stmt.target.name, line=line, col=col)
                self._emit(
                    IRInstr(
                        op=IROp.DICT_SET,
                        args=(container.index, key_slot.index, val_slot.index),
                        arg_types=(IRType.DICT, IRType.STR, val_slot.ir_type),
                        extra=self.filename,
                        line=line,
                        column=col,
                    )
                )
                self._record_dict_write(stmt.target.target, container.index, IRType.STR, LiteralExpr(value=stmt.target.name, line=line, column=col), val_slot.ir_type)
                return

            self._unsupported("assignment target", line, col)

        if isinstance(stmt, IfStmt):
            end_blk = self._cur_fn.new_block("if_end")  # type: ignore[union-attr]
            branches = [(stmt.condition, stmt.then_body)] + [
                (eb.condition, eb.body) for eb in stmt.elif_branches
            ]
            for cond_expr, body in branches:
                cond_slot = self._to_bool(self._lower_expr(cond_expr), cond_expr.line, cond_expr.column)
                then_blk = self._cur_fn.new_block("then")  # type: ignore[union-attr]
                next_blk = self._cur_fn.new_block("next")  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.BRANCH, args=(cond_slot.index,), extra=(then_blk.label, next_blk.label), line=cond_expr.line, column=cond_expr.column))
                self._cur_blk = then_blk
                for s in body:
                    if self._cur_blk.is_terminated:
                        break
                    self._lower_stmt(s)
                if not self._cur_blk.is_terminated:
                    self._emit(IRInstr(op=IROp.JUMP, extra=end_blk.label, line=line, column=col))
                self._cur_blk = next_blk

            for s in stmt.else_body:
                if self._cur_blk.is_terminated:
                    break
                self._lower_stmt(s)
            if not self._cur_blk.is_terminated:
                self._emit(IRInstr(op=IROp.JUMP, extra=end_blk.label, line=line, column=col))
            self._cur_blk = end_blk
            return

        if isinstance(stmt, WhileStmt):
            cond_blk = self._cur_fn.new_block("while_cond")  # type: ignore[union-attr]
            body_blk = self._cur_fn.new_block("while_body")  # type: ignore[union-attr]
            end_blk = self._cur_fn.new_block("while_end")    # type: ignore[union-attr]

            self._emit(IRInstr(op=IROp.JUMP, extra=cond_blk.label, line=line, column=col))
            self._cur_blk = cond_blk
            cond_slot = self._to_bool(self._lower_expr(stmt.condition), stmt.condition.line, stmt.condition.column)
            self._emit(IRInstr(op=IROp.BRANCH, args=(cond_slot.index,), extra=(body_blk.label, end_blk.label), line=line, column=col))

            self._cur_blk = body_blk
            self._loops.append(_LoopTargets(continue_label=cond_blk.label, break_label=end_blk.label))
            try:
                for s in stmt.body:
                    if self._cur_blk.is_terminated:
                        break
                    self._lower_stmt(s)
            finally:
                self._loops.pop()
            if not self._cur_blk.is_terminated:
                self._emit(IRInstr(op=IROp.JUMP, extra=cond_blk.label, line=line, column=col))
            self._cur_blk = end_blk
            return

        if isinstance(stmt, RepeatStmt):
            count_slot = self._lower_expr(stmt.count)
            if count_slot.ir_type != IRType.I64:
                raise JavNativeCompileError(
                    "Repeat count must be an integer.",
                    filename=self.filename,
                    line=stmt.count.line,
                    column=stmt.count.column,
                )
            self._emit(IRInstr(op=IROp.CHECK_REPEAT, args=(count_slot.index,), extra=self.filename, line=line, column=col))
            limit_slot = self._cur_fn.new_slot("__rep_n", IRType.I64)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.COPY, dst=limit_slot.index, args=(count_slot.index,), ir_type=IRType.I64, line=line, column=col))
            idx_slot = self._cur_fn.new_slot("__rep_i", IRType.I64)    # type: ignore[union-attr]
            zero = self._emit_const(IRType.I64, 0, line=line, col=col)
            self._emit(IRInstr(op=IROp.COPY, dst=idx_slot.index, args=(zero.index,), ir_type=IRType.I64, line=line, column=col))

            cond_blk = self._cur_fn.new_block("rep_cond")  # type: ignore[union-attr]
            body_blk = self._cur_fn.new_block("rep_body")  # type: ignore[union-attr]
            inc_blk = self._cur_fn.new_block("rep_inc")    # type: ignore[union-attr]
            end_blk = self._cur_fn.new_block("rep_end")    # type: ignore[union-attr]

            self._emit(IRInstr(op=IROp.JUMP, extra=cond_blk.label, line=line, column=col))
            self._cur_blk = cond_blk
            cmp_slot = self._cur_fn.new_slot("__rep_cmp", IRType.BOOL)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.CMP_I64, dst=cmp_slot.index, args=(idx_slot.index, limit_slot.index), extra="<", ir_type=IRType.BOOL, line=line, column=col))
            self._emit(IRInstr(op=IROp.BRANCH, args=(cmp_slot.index,), extra=(body_blk.label, end_blk.label), line=line, column=col))

            self._cur_blk = body_blk
            self._loops.append(_LoopTargets(continue_label=inc_blk.label, break_label=end_blk.label))
            try:
                for s in stmt.body:
                    if self._cur_blk.is_terminated:
                        break
                    self._lower_stmt(s)
            finally:
                self._loops.pop()
            if not self._cur_blk.is_terminated:
                self._emit(IRInstr(op=IROp.JUMP, extra=inc_blk.label, line=line, column=col))

            self._cur_blk = inc_blk
            one = self._emit_const(IRType.I64, 1, line=line, col=col)
            nxt = self._cur_fn.new_slot("__rep_nxt", IRType.I64)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.ADD_I64, dst=nxt.index, args=(idx_slot.index, one.index), ir_type=IRType.I64, line=line, column=col))
            self._emit(IRInstr(op=IROp.COPY, dst=idx_slot.index, args=(nxt.index,), ir_type=IRType.I64, line=line, column=col))
            self._emit(IRInstr(op=IROp.JUMP, extra=cond_blk.label, line=line, column=col))
            self._cur_blk = end_blk
            return

        if isinstance(stmt, ForEachStmt):
            iterable = self._lower_expr(stmt.iterable)
            is_dict = iterable.ir_type == IRType.DICT
            if iterable.ir_type not in (IRType.LIST, IRType.STR, IRType.DICT):
                self._unsupported(f"for-each loop over '{iterable.ir_type.value}'", line, col)

            dict_key_type = IRType.STR
            if is_dict:
                if isinstance(stmt.iterable, Identifier) and stmt.iterable.name in self._dict_key_types:
                    dict_key_type = self._dict_key_types[stmt.iterable.name]
                elif iterable.index in self._slot_dict_key_type:
                    dict_key_type = self._slot_dict_key_type[iterable.index]
                keys_slot = self._cur_fn.new_slot("__for_keys", IRType.LIST)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.DICT_KEYS, dst=keys_slot.index, args=(iterable.index,), ir_type=IRType.LIST, line=line, column=col))
                iterable = keys_slot

            idx_slot = self._cur_fn.new_slot("__for_i", IRType.I64)  # type: ignore[union-attr]
            len_slot = self._cur_fn.new_slot("__for_n", IRType.I64)  # type: ignore[union-attr]
            zero = self._emit_const(IRType.I64, 0, line=line, col=col)
            self._emit(IRInstr(op=IROp.COPY, dst=idx_slot.index, args=(zero.index,), ir_type=IRType.I64, line=line, column=col))
            len_op = IROp.LIST_LEN if iterable.ir_type == IRType.LIST else IROp.STR_LEN
            self._emit(IRInstr(op=len_op, dst=len_slot.index, args=(iterable.index,), ir_type=IRType.I64, line=line, column=col))

            elem_type = IRType.STR
            if is_dict:
                elem_type = dict_key_type
            elif iterable.ir_type == IRType.LIST:
                if isinstance(stmt.iterable, Identifier) and stmt.iterable.name in self._list_elem_types:
                    elem_type = self._list_elem_types[stmt.iterable.name]
                elif iterable.index in self._slot_list_elem_type:
                    elem_type = self._slot_list_elem_type[iterable.index]
                elif isinstance(stmt.iterable, ListExpr) and stmt.iterable.elements:
                    elem_type = self._quick_expr_type(stmt.iterable.elements[0]) or IRType.I64
                else:
                    elem_type = IRType.I64

            item_slot = self._cur_fn.new_slot(stmt.variable, elem_type)  # type: ignore[union-attr]
            self._vars[stmt.variable] = item_slot

            cond_blk = self._cur_fn.new_block("for_cond")  # type: ignore[union-attr]
            body_blk = self._cur_fn.new_block("for_body")  # type: ignore[union-attr]
            inc_blk = self._cur_fn.new_block("for_inc")    # type: ignore[union-attr]
            end_blk = self._cur_fn.new_block("for_end")    # type: ignore[union-attr]

            self._emit(IRInstr(op=IROp.JUMP, extra=cond_blk.label, line=line, column=col))
            self._cur_blk = cond_blk
            cmp_slot = self._cur_fn.new_slot("__for_cmp", IRType.BOOL)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.CMP_I64, dst=cmp_slot.index, args=(idx_slot.index, len_slot.index), extra="<", ir_type=IRType.BOOL, line=line, column=col))
            self._emit(IRInstr(op=IROp.BRANCH, args=(cmp_slot.index,), extra=(body_blk.label, end_blk.label), line=line, column=col))

            self._cur_blk = body_blk
            if iterable.ir_type == IRType.LIST:
                self._emit(
                    IRInstr(
                        op=IROp.LIST_GET,
                        dst=item_slot.index,
                        args=(iterable.index, idx_slot.index),
                        extra=(elem_type.runtime_tag(), self.filename),
                        ir_type=elem_type,
                        line=line,
                        column=col,
                    )
                )
            else:
                self._emit(
                    IRInstr(
                        op=IROp.STR_GET,
                        dst=item_slot.index,
                        args=(iterable.index, idx_slot.index),
                        extra=self.filename,
                        ir_type=IRType.STR,
                        line=line,
                        column=col,
                    )
                )

            self._loops.append(_LoopTargets(continue_label=inc_blk.label, break_label=end_blk.label))
            try:
                for s in stmt.body:
                    if self._cur_blk.is_terminated:
                        break
                    self._lower_stmt(s)
            finally:
                self._loops.pop()
            if not self._cur_blk.is_terminated:
                self._emit(IRInstr(op=IROp.JUMP, extra=inc_blk.label, line=line, column=col))

            self._cur_blk = inc_blk
            one = self._emit_const(IRType.I64, 1, line=line, col=col)
            nxt = self._cur_fn.new_slot("__for_nxt", IRType.I64)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.ADD_I64, dst=nxt.index, args=(idx_slot.index, one.index), ir_type=IRType.I64, line=line, column=col))
            self._emit(IRInstr(op=IROp.COPY, dst=idx_slot.index, args=(nxt.index,), ir_type=IRType.I64, line=line, column=col))
            self._emit(IRInstr(op=IROp.JUMP, extra=cond_blk.label, line=line, column=col))
            self._cur_blk = end_blk
            return

        if isinstance(stmt, StopStmt):
            if not self._loops:
                raise JavNativeCompileError("'stop' used outside of a loop.", filename=self.filename, line=line, column=col)
            self._emit(IRInstr(op=IROp.JUMP, extra=self._loops[-1].break_label, line=line, column=col))
            return

        if isinstance(stmt, SkipStmt):
            if not self._loops:
                raise JavNativeCompileError("'skip' used outside of a loop.", filename=self.filename, line=line, column=col)
            self._emit(IRInstr(op=IROp.JUMP, extra=self._loops[-1].continue_label, line=line, column=col))
            return

        if isinstance(stmt, ReturnStmt):
            if self._cur_fn is None or self._cur_fn.is_entry:
                raise JavNativeCompileError("'return' used outside of a function.", filename=self.filename, line=line, column=col)
            if self._async_task_slot is not None:
                ret_t = self._async_ret_type
                if stmt.value is not None:
                    val = self._lower_expr(stmt.value)
                    if ret_t == IRType.F64 and val.ir_type == IRType.I64:
                        val = self._cast_to_f64(val, line, col)
                    elif ret_t == IRType.NONE and val.ir_type != IRType.NONE:
                        # Refine inferred async return type when body returns a concrete value
                        ret_t = val.ir_type
                        self._async_ret_type = val.ir_type
                else:
                    val = self._emit_const(IRType.NONE, None, line=line, col=col)
                self._emit(
                    IRInstr(
                        op=IROp.TASK_COMPLETE,
                        args=(self._async_task_slot.index, val.index),
                        arg_types=(IRType.TASK, val.ir_type),
                        line=line,
                        column=col,
                    )
                )
                one = self._emit_const(IRType.I64, 1, line=line, col=col)
                self._emit(IRInstr(op=IROp.RET, args=(one.index,), ir_type=IRType.I64, line=line, column=col))
                return
            ret_t = self._cur_fn.return_type
            if stmt.value is not None:
                val = self._lower_expr(stmt.value)
                if ret_t == IRType.F64 and val.ir_type == IRType.I64:
                    val = self._cast_to_f64(val, line, col)
                elif val.ir_type != ret_t:
                    raise JavNativeCompileError(
                        f"Return type mismatch in '{self._cur_fn.name}': expected {ret_t.value}, got {val.ir_type.value}.",
                        filename=self.filename,
                        line=line,
                        column=col,
                    )
                if val.ir_type == IRType.CLOSURE and isinstance(stmt.value, Identifier) and stmt.value.name in self._closure_sigs:
                    self._fn_return_closure_sig[self._cur_fn.name] = self._closure_sigs[stmt.value.name]
            else:
                val = self._emit_const(IRType.NONE, None, line=line, col=col)
            self._emit(IRInstr(op=IROp.RET, args=(val.index,), ir_type=ret_t, line=line, column=col))
            return

        if isinstance(stmt, FailStmt):
            msg = self._lower_expr(stmt.message)
            if msg.ir_type != IRType.STR:
                msg_s = self._cur_fn.new_slot("__fail_msg", IRType.STR)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.TO_TEXT, dst=msg_s.index, args=(msg.index,), arg_types=(msg.ir_type,), ir_type=IRType.STR, line=line, column=col))
                msg = msg_s
            exc_target = self._get_exc_target()
            if exc_target is not None:
                self._emit(IRInstr(op=IROp.EXC_THROW, args=(msg.index,), extra=("RuntimeError", self.filename), line=line, column=col))
                self._emit(IRInstr(op=IROp.CHECK_EXC, extra=exc_target, line=line, column=col))
                self._emit(IRInstr(op=IROp.JUMP, extra=exc_target, line=line, column=col))
                return
            self._emit(IRInstr(op=IROp.PANIC, args=(msg.index,), extra=self.filename, line=line, column=col))
            return

        if isinstance(stmt, TryStmt):
            assert self._cur_fn is not None
            unwind_blk = self._cur_fn.new_block("try_unwind")
            catch_blk = self._cur_fn.new_block("catch")
            end_blk = self._cur_fn.new_block("try_end")

            self._emit(IRInstr(op=IROp.TRY_PUSH, line=line, column=col))
            self._exc_targets.append(unwind_blk.label)
            try:
                for s in stmt.try_body:
                    if self._cur_blk.is_terminated:
                        break
                    self._lower_stmt(s)
            finally:
                self._exc_targets.pop()

            if not self._cur_blk.is_terminated:
                self._emit(IRInstr(op=IROp.TRY_POP, line=line, column=col))
                self._emit(IRInstr(op=IROp.JUMP, extra=end_blk.label, line=line, column=col))

            # Exception unwind landing pad (pops try_depth before entering catch body)
            self._cur_blk = unwind_blk
            self._emit(IRInstr(op=IROp.TRY_POP, line=line, column=col))
            self._emit(IRInstr(op=IROp.JUMP, extra=catch_blk.label, line=line, column=col))

            # Catch block (takes active exception message into owned STR slot & clears state)
            self._cur_blk = catch_blk
            err_slot = self._cur_fn.new_slot(stmt.error_name or "__catch_err", IRType.STR)
            self._emit(IRInstr(op=IROp.EXC_TAKE, dst=err_slot.index, ir_type=IRType.STR, line=line, column=col))
            prev_err = self._vars.get(stmt.error_name) if stmt.error_name else None
            if stmt.error_name:
                self._vars[stmt.error_name] = err_slot
            for s in stmt.catch_body:
                if self._cur_blk.is_terminated:
                    break
                self._lower_stmt(s)
            if stmt.error_name and prev_err is not None:
                self._vars[stmt.error_name] = prev_err
            elif stmt.error_name:
                self._vars.pop(stmt.error_name, None)
            if not self._cur_blk.is_terminated:
                self._emit(IRInstr(op=IROp.JUMP, extra=end_blk.label, line=line, column=col))

            self._cur_blk = end_blk
            return

        if isinstance(stmt, ExprStmt):
            if isinstance(stmt.expression, Identifier):
                target_ir = self._local_fn_map.get(stmt.expression.name)
                if target_ir and target_ir in self._fn_sigs:
                    sig = self._fn_sigs[target_ir]
                    if len(sig.params) == 0:
                        dst = self._cur_fn.new_slot("__call_tmp", sig.return_type)  # type: ignore[union-attr]
                        self._emit(IRInstr(op=IROp.CALL, dst=dst.index, extra=sig.ir_name, ir_type=sig.return_type, line=line, column=col))
                        self._emit_exc_check(line, col)
                        return
                elif stmt.expression.name in self._closure_sigs:
                    p_types, ret_t = self._closure_sigs[stmt.expression.name]
                    if len(p_types) == 0:
                        cl_slot = self._vars[stmt.expression.name]
                        dst = self._cur_fn.new_slot("__cl_tmp", ret_t)  # type: ignore[union-attr]
                        self._emit(IRInstr(op=IROp.CALL_CLOSURE, dst=dst.index, args=(cl_slot.index,), ir_type=ret_t, line=line, column=col))
                        self._emit_exc_check(line, col)
                        return
            self._lower_expr(stmt.expression)
            return

        if isinstance(stmt, FunctionStmt):
            self._lower_nested_closure(stmt)
            return
        if isinstance(stmt, ImportStmt):
            self._unsupported(f"import '{stmt.target}'", line, col)
        if isinstance(stmt, ExpectStmt):
            actual = self._lower_expr(stmt.actual)
            m = stmt.matcher
            if m == "to_equal" and stmt.expected is not None:
                expected = self._lower_expr(stmt.expected)
                self._emit(IRInstr(op=IROp.EXPECT_EQ, args=(actual.index, expected.index), arg_types=(actual.ir_type, expected.ir_type), extra=self.filename, line=line, column=col))
                self._emit_exc_check(line, col)
                return
            if m == "to_not_equal" and stmt.expected is not None:
                expected = self._lower_expr(stmt.expected)
                self._emit(IRInstr(op=IROp.EXPECT_NEQ, args=(actual.index, expected.index), arg_types=(actual.ir_type, expected.ir_type), extra=self.filename, line=line, column=col))
                self._emit_exc_check(line, col)
                return
            if m in ("to_be_true", "to_be_false"):
                ab = self._to_bool(actual, line, col)
                self._emit(IRInstr(op=IROp.EXPECT_BOOL, args=(ab.index,), extra=(m == "to_be_true"), line=line, column=col))
                self._emit_exc_check(line, col)
                return
            if m in ("to_be_nothing", "to_be_none"):
                self._emit(IRInstr(op=IROp.EXPECT_NONE, args=(actual.index,), arg_types=(actual.ir_type,), line=line, column=col))
                self._emit_exc_check(line, col)
                return
            self._unsupported(f"expect matcher '{m}'", line, col)

        self._unsupported(f"statement '{type(stmt).__name__}'", line, col)

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------

    def _lower_expr(self, expr: Expr) -> IRSlot:
        line, col = expr.line, expr.column

        if isinstance(expr, LiteralExpr):
            v = expr.value
            if v is None:
                return self._emit_const(IRType.NONE, None, line=line, col=col)
            if isinstance(v, bool):
                return self._emit_const(IRType.BOOL, v, line=line, col=col)
            if isinstance(v, float):
                return self._emit_const(IRType.F64, v, line=line, col=col)
            if isinstance(v, int):
                return self._emit_const(IRType.I64, v, line=line, col=col)
            if isinstance(v, str):
                return self._emit_const(IRType.STR, v, line=line, col=col)
            self._unsupported(f"literal {v!r}", line, col)

        if isinstance(expr, Identifier):
            if expr.name in self._cell_vars:
                cell_slot, inner_t = self._cell_vars[expr.name]
                dst = self._cur_fn.new_slot(f"__cget_{expr.name}", inner_t)  # type: ignore[union-attr]
                self._emit(
                    IRInstr(
                        op=IROp.CELL_GET,
                        dst=dst.index,
                        args=(cell_slot.index,),
                        arg_types=(IRType.CELL,),
                        ir_type=inner_t,
                        line=line,
                        column=col,
                    )
                )
                if inner_t == IRType.DICT and expr.name in self._dict_field_types:
                    self._slot_dict_fields[dst.index] = dict(self._dict_field_types[expr.name])
                elif inner_t == IRType.LIST and expr.name in self._list_elem_types:
                    self._slot_list_elem_type[dst.index] = self._list_elem_types[expr.name]
                elif inner_t == IRType.TASK and expr.name in self._var_task_result_type:
                    self._slot_task_result_type[dst.index] = self._var_task_result_type[expr.name]
                    if expr.name in self._var_task_dict_fields:
                        self._slot_task_dict_fields[dst.index] = dict(self._var_task_dict_fields[expr.name])
                return dst
            slot = self._vars.get(expr.name)
            if slot is None and expr.name in self._module_globals:
                gsym, gt = self._module_globals[expr.name]
                dst = self._cur_fn.new_slot(f"__gget_{expr.name}", gt)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.GLOBAL_GET, dst=dst.index, extra=gsym, ir_type=gt, line=line, column=col))
                return dst
            if slot is None:
                raise JavNativeCompileError(
                    f"Unknown variable: {expr.name}",
                    filename=self.filename,
                    line=line,
                    column=col,
                    suggestion="Declare the variable in the same scope before using it in native compilation.",
                )
            return slot

        if isinstance(expr, ListExpr):
            lst_slot = self._cur_fn.new_slot("__list", IRType.LIST)  # type: ignore[union-attr]
            cap_slot = self._emit_const(IRType.I64, max(4, len(expr.elements)), line=line, col=col)
            self._emit(IRInstr(op=IROp.LIST_NEW, dst=lst_slot.index, args=(cap_slot.index,), ir_type=IRType.LIST, line=line, column=col))
            for el in expr.elements:
                el_slot = self._lower_expr(el)
                self._emit(IRInstr(op=IROp.LIST_APPEND, args=(lst_slot.index, el_slot.index), arg_types=(IRType.LIST, el_slot.ir_type), line=line, column=col))
            return lst_slot

        if isinstance(expr, DictExpr):
            dict_slot = self._cur_fn.new_slot("__dict", IRType.DICT)  # type: ignore[union-attr]
            cap_slot = self._emit_const(IRType.I64, max(8, len(expr.entries) * 2), line=line, col=col)
            self._emit(IRInstr(op=IROp.DICT_NEW, dst=dict_slot.index, args=(cap_slot.index,), ir_type=IRType.DICT, line=line, column=col))
            fields: dict[str, IRType] = {}
            child_fields: dict[str, dict[str, IRType]] = {}
            key_t: IRType | None = None
            val_t: IRType | None = None
            for entry in expr.entries:
                k_slot = self._lower_expr(entry.key)
                self._validate_dict_key_type(k_slot.ir_type, entry.key.line, entry.key.column)
                v_slot = self._lower_expr(entry.value)
                self._emit(
                    IRInstr(
                        op=IROp.DICT_SET,
                        args=(dict_slot.index, k_slot.index, v_slot.index),
                        arg_types=(IRType.DICT, k_slot.ir_type, v_slot.ir_type),
                        extra=self.filename,
                        line=line,
                        column=col,
                    )
                )
                if key_t is None:
                    key_t = k_slot.ir_type
                if val_t is None:
                    val_t = v_slot.ir_type
                if isinstance(entry.key, LiteralExpr) and isinstance(entry.key.value, str):
                    fields[entry.key.value] = v_slot.ir_type
                    if v_slot.ir_type == IRType.DICT and v_slot.index in self._slot_dict_fields:
                        child_fields[entry.key.value] = dict(self._slot_dict_fields[v_slot.index])
            self._slot_dict_fields[dict_slot.index] = fields
            if child_fields:
                self._slot_dict_child_fields[dict_slot.index] = child_fields
            if key_t is not None:
                self._slot_dict_key_type[dict_slot.index] = key_t
            if val_t is not None:
                self._slot_dict_val_type[dict_slot.index] = val_t
            return dict_slot

        if isinstance(expr, AwaitExpr):
            operand_expr = expr.operand
            # Inside an `async function`, transparently upgrade `await http.get(...)` /
            # `await http.post(...)` to nonblocking `http.get_async(...)` / `http.post_async(...)`.
            if (
                self._async_task_slot is not None
                and isinstance(operand_expr, CallExpr)
                and isinstance(operand_expr.callee, MemberExpr)
                and isinstance(operand_expr.callee.target, Identifier)
                and self._stdlib_imports.get(operand_expr.callee.target.name) == "http"
                and operand_expr.callee.name in ("get", "post")
            ):
                async_name = "get_async" if operand_expr.callee.name == "get" else "post_async"
                operand_expr = CallExpr(
                    callee=MemberExpr(target=operand_expr.callee.target, name=async_name, line=line, column=col),
                    arguments=operand_expr.arguments,
                    line=line,
                    column=col,
                )
            task_slot = self._lower_expr(operand_expr)
            if task_slot.ir_type != IRType.TASK:
                raise JavNativeCompileError(
                    f"Cannot await value of type '{task_slot.ir_type.value}' (expected a task).",
                    filename=self.filename,
                    line=line,
                    column=col,
                )
            res_t = self._slot_task_result_type.get(task_slot.index, IRType.NONE)
            if self._pending_type_hint is not None:
                res_t = self._pending_type_hint
            if self._async_task_slot is not None:
                assert self._cur_fn is not None
                # Balance global try_depth across cooperative suspension so other tasks stay unaffected
                saved_try_depth = len(self._exc_targets)
                for _ in range(saved_try_depth):
                    self._emit(IRInstr(op=IROp.TRY_POP, line=line, column=col))
                next_state = len(self._async_resume_states) + 1
                self._emit(
                    IRInstr(
                        op=IROp.TASK_YIELD_ON,
                        args=(self._async_task_slot.index, task_slot.index),
                        arg_types=(IRType.TASK, IRType.TASK),
                        extra=next_state,
                        line=line,
                        column=col,
                    )
                )
                zero_ret = self._emit_const(IRType.I64, 0, line=line, col=col)
                self._emit(IRInstr(op=IROp.RET, args=(zero_ret.index,), ir_type=IRType.I64, line=line, column=col))
                resume_blk = self._cur_fn.new_block(f"async_resume_{next_state}")
                self._async_resume_states.append((next_state, resume_blk.label))
                self._cur_blk = resume_blk
                for _ in range(saved_try_depth):
                    self._emit(IRInstr(op=IROp.TRY_PUSH, line=line, column=col))
                dst = self._cur_fn.new_slot("__await", res_t)
                self._emit(
                    IRInstr(
                        op=IROp.TASK_TAKE_RESULT,
                        dst=dst.index,
                        args=(self._async_task_slot.index,),
                        arg_types=(IRType.TASK,),
                        extra=(res_t.runtime_tag(), self.filename),
                        ir_type=res_t,
                        line=line,
                        column=col,
                    )
                )
                self._emit_exc_check(line, col)
                if res_t == IRType.DICT and task_slot.index in self._slot_task_dict_fields:
                    self._slot_dict_fields[dst.index] = dict(self._slot_task_dict_fields[task_slot.index])
                return dst
            dst = self._cur_fn.new_slot("__await", res_t)  # type: ignore[union-attr]
            self._emit(
                IRInstr(
                    op=IROp.AWAIT_TASK,
                    dst=dst.index,
                    args=(task_slot.index,),
                    arg_types=(IRType.TASK,),
                    extra=(res_t.runtime_tag(), self.filename),
                    ir_type=res_t,
                    line=line,
                    column=col,
                )
            )
            self._emit_exc_check(line, col)
            if res_t == IRType.DICT and task_slot.index in self._slot_task_dict_fields:
                self._slot_dict_fields[dst.index] = dict(self._slot_task_dict_fields[task_slot.index])
            return dst

        if isinstance(expr, MemberExpr):
            # Native stdlib constants (e.g., `math.pi`, `math.e`)
            if isinstance(expr.target, Identifier):
                std_mod = self._stdlib_imports.get(expr.target.name)
                if std_mod and expr.name in NATIVE_STDLIB_CONSTANTS.get(std_mod, {}):
                    ct, cv = NATIVE_STDLIB_CONSTANTS[std_mod][expr.name]
                    return self._emit_const(ct, cv, line=line, col=col)
                # Explicit cross-module shared global read: `mod.count`
                imp_globs = self._imported_globals.get(expr.target.name)
                if imp_globs and expr.name in imp_globs:
                    gsym, gt = imp_globs[expr.name]
                    dst = self._cur_fn.new_slot(f"__gget_{expr.name}", gt)  # type: ignore[union-attr]
                    self._emit(IRInstr(op=IROp.GLOBAL_GET, dst=dst.index, extra=gsym, ir_type=gt, line=line, column=col))
                    return dst
            container = self._lower_expr(expr.target)
            if container.ir_type != IRType.DICT:
                self._unsupported(f"member access '.{expr.name}' on {container.ir_type.value}", line, col)
            key_slot = self._emit_const(IRType.STR, expr.name, line=line, col=col)
            val_t = self._lookup_dict_val_type(expr.target, container.index, expr.name)
            if self._pending_type_hint is not None:
                val_t = self._pending_type_hint
            dst = self._cur_fn.new_slot("__dget", val_t)  # type: ignore[union-attr]
            self._emit(
                IRInstr(
                    op=IROp.DICT_GET,
                    dst=dst.index,
                    args=(container.index, key_slot.index),
                    arg_types=(IRType.DICT, IRType.STR),
                    extra=(val_t.runtime_tag(), self.filename),
                    ir_type=val_t,
                    line=line,
                    column=col,
                )
            )
            self._emit_exc_check(line, col)
            if val_t == IRType.DICT:
                cf = self._slot_dict_child_fields.get(container.index, {}).get(expr.name)
                if cf is not None:
                    self._slot_dict_fields[dst.index] = dict(cf)
            return dst

        if isinstance(expr, UnaryExpr):
            op_slot = self._lower_expr(expr.operand)
            if expr.operator == "not":
                b_slot = self._to_bool(op_slot, line, col)
                dst = self._cur_fn.new_slot("__not", IRType.BOOL)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.NOT, dst=dst.index, args=(b_slot.index,), ir_type=IRType.BOOL, line=line, column=col))
                return dst
            if expr.operator == "-":
                if op_slot.ir_type == IRType.I64:
                    dst = self._cur_fn.new_slot("__neg", IRType.I64)  # type: ignore[union-attr]
                    self._emit(IRInstr(op=IROp.NEG_I64, dst=dst.index, args=(op_slot.index,), ir_type=IRType.I64, line=line, column=col))
                    return dst
                if op_slot.ir_type == IRType.F64:
                    dst = self._cur_fn.new_slot("__neg", IRType.F64)  # type: ignore[union-attr]
                    self._emit(IRInstr(op=IROp.NEG_F64, dst=dst.index, args=(op_slot.index,), ir_type=IRType.F64, line=line, column=col))
                    return dst
                raise JavNativeCompileError(f"Cannot negate a {op_slot.ir_type.value} value.", filename=self.filename, line=line, column=col)

        if isinstance(expr, BinaryExpr):
            return self._lower_binary(expr)

        if isinstance(expr, IndexExpr):
            container = self._lower_expr(expr.target)
            idx_slot = self._lower_expr(expr.index)
            if container.ir_type == IRType.DICT:
                self._validate_dict_key_type(idx_slot.ir_type, expr.index.line, expr.index.column)
                lit_key = expr.index.value if isinstance(expr.index, LiteralExpr) and isinstance(expr.index.value, str) else None
                val_t = self._lookup_dict_val_type(expr.target, container.index, lit_key)
                if self._pending_type_hint is not None:
                    val_t = self._pending_type_hint
                dst = self._cur_fn.new_slot("__dget", val_t)  # type: ignore[union-attr]
                self._emit(
                    IRInstr(
                        op=IROp.DICT_GET,
                        dst=dst.index,
                        args=(container.index, idx_slot.index),
                        arg_types=(IRType.DICT, idx_slot.ir_type),
                        extra=(val_t.runtime_tag(), self.filename),
                        ir_type=val_t,
                        line=line,
                        column=col,
                    )
                )
                self._emit_exc_check(line, col)
                if val_t == IRType.DICT and lit_key is not None:
                    cf = self._slot_dict_child_fields.get(container.index, {}).get(lit_key)
                    if cf is not None:
                        self._slot_dict_fields[dst.index] = dict(cf)
                return dst
            if idx_slot.ir_type != IRType.I64:
                raise JavNativeCompileError("Index must be an integer.", filename=self.filename, line=line, column=col)
            if container.ir_type == IRType.STR:
                dst = self._cur_fn.new_slot("__ch", IRType.STR)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.STR_GET, dst=dst.index, args=(container.index, idx_slot.index), extra=self.filename, ir_type=IRType.STR, line=line, column=col))
                return dst
            if container.ir_type == IRType.LIST:
                elem_t = IRType.I64
                if isinstance(expr.target, Identifier) and expr.target.name in self._list_elem_types:
                    elem_t = self._list_elem_types[expr.target.name]
                dst = self._cur_fn.new_slot("__elem", elem_t)  # type: ignore[union-attr]
                self._emit(
                    IRInstr(
                        op=IROp.LIST_GET,
                        dst=dst.index,
                        args=(container.index, idx_slot.index),
                        extra=(elem_t.runtime_tag(), self.filename),
                        ir_type=elem_t,
                        line=line,
                        column=col,
                    )
                )
                self._emit_exc_check(line, col)
                return dst
            self._unsupported(f"indexing into '{container.ir_type.value}'", line, col)

        if isinstance(expr, CallExpr):
            return self._lower_call(expr)

        self._unsupported(f"expression '{type(expr).__name__}'", line, col)

    def _lower_binary(self, expr: BinaryExpr) -> IRSlot:
        line, col = expr.line, expr.column
        op = expr.operator

        # Short-circuit logical `and` / `or`
        if op in ("and", "or"):
            res_slot = self._cur_fn.new_slot("__logic", IRType.BOOL)  # type: ignore[union-attr]
            left_b = self._to_bool(self._lower_expr(expr.left), line, col)
            rhs_blk = self._cur_fn.new_block("logic_rhs")      # type: ignore[union-attr]
            short_blk = self._cur_fn.new_block("logic_short")  # type: ignore[union-attr]
            end_blk = self._cur_fn.new_block("logic_end")      # type: ignore[union-attr]
            if op == "and":
                self._emit(IRInstr(op=IROp.BRANCH, args=(left_b.index,), extra=(rhs_blk.label, short_blk.label), line=line, column=col))
                short_val = False
            else:
                self._emit(IRInstr(op=IROp.BRANCH, args=(left_b.index,), extra=(short_blk.label, rhs_blk.label), line=line, column=col))
                short_val = True

            self._cur_blk = short_blk
            sv = self._emit_const(IRType.BOOL, short_val, line=line, col=col)
            self._emit(IRInstr(op=IROp.COPY, dst=res_slot.index, args=(sv.index,), ir_type=IRType.BOOL, line=line, column=col))
            self._emit(IRInstr(op=IROp.JUMP, extra=end_blk.label, line=line, column=col))

            self._cur_blk = rhs_blk
            right_b = self._to_bool(self._lower_expr(expr.right), line, col)
            self._emit(IRInstr(op=IROp.COPY, dst=res_slot.index, args=(right_b.index,), ir_type=IRType.BOOL, line=line, column=col))
            self._emit(IRInstr(op=IROp.JUMP, extra=end_blk.label, line=line, column=col))

            self._cur_blk = end_blk
            return res_slot

        left = self._lower_expr(expr.left)
        right = self._lower_expr(expr.right)

        if op == "+":
            if left.ir_type == IRType.STR or right.ir_type == IRType.STR:
                dst = self._cur_fn.new_slot("__cat", IRType.STR)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.STR_CONCAT, dst=dst.index, args=(left.index, right.index), arg_types=(left.ir_type, right.ir_type), ir_type=IRType.STR, line=line, column=col))
                return dst
            if left.ir_type == IRType.I64 and right.ir_type == IRType.I64:
                dst = self._cur_fn.new_slot("__add", IRType.I64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.ADD_I64, dst=dst.index, args=(left.index, right.index), ir_type=IRType.I64, line=line, column=col))
                return dst
            if left.ir_type.is_numeric and right.ir_type.is_numeric:
                lf = self._cast_to_f64(left, line, col)
                rf = self._cast_to_f64(right, line, col)
                dst = self._cur_fn.new_slot("__fadd", IRType.F64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.ADD_F64, dst=dst.index, args=(lf.index, rf.index), ir_type=IRType.F64, line=line, column=col))
                return dst
            raise JavNativeCompileError(f"Cannot add {left.ir_type.value} and {right.ir_type.value}.", filename=self.filename, line=line, column=col)

        if op == "*":
            if left.ir_type == IRType.STR and right.ir_type == IRType.I64:
                dst = self._cur_fn.new_slot("__rep", IRType.STR)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.STR_REPEAT, dst=dst.index, args=(left.index, right.index), ir_type=IRType.STR, line=line, column=col))
                return dst
            if right.ir_type == IRType.STR and left.ir_type == IRType.I64:
                dst = self._cur_fn.new_slot("__rep", IRType.STR)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.STR_REPEAT, dst=dst.index, args=(right.index, left.index), ir_type=IRType.STR, line=line, column=col))
                return dst

        if op in ("-", "*", "%", "**"):
            if left.ir_type == IRType.I64 and right.ir_type == IRType.I64:
                op_map = {"-": IROp.SUB_I64, "*": IROp.MUL_I64, "%": IROp.MOD_I64, "**": IROp.POW_I64}
                dst = self._cur_fn.new_slot("__arith", IRType.I64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=op_map[op], dst=dst.index, args=(left.index, right.index), extra=self.filename, ir_type=IRType.I64, line=line, column=col))
                if op in ("%", "**"):
                    self._emit_exc_check(line, col)
                return dst
            if left.ir_type.is_numeric and right.ir_type.is_numeric:
                lf = self._cast_to_f64(left, line, col)
                rf = self._cast_to_f64(right, line, col)
                op_map_f = {"-": IROp.SUB_F64, "*": IROp.MUL_F64, "%": IROp.MOD_F64, "**": IROp.POW_F64}
                dst = self._cur_fn.new_slot("__farith", IRType.F64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=op_map_f[op], dst=dst.index, args=(lf.index, rf.index), extra=self.filename, ir_type=IRType.F64, line=line, column=col))
                if op == "%":
                    self._emit_exc_check(line, col)
                return dst
            raise JavNativeCompileError(f"Operator '{op}' expects numbers, got {left.ir_type.value} and {right.ir_type.value}.", filename=self.filename, line=line, column=col)

        if op == "/":
            if left.ir_type == IRType.I64 and right.ir_type == IRType.I64:
                dst = self._cur_fn.new_slot("__div", IRType.F64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.DIV_I64, dst=dst.index, args=(left.index, right.index), extra=self.filename, ir_type=IRType.F64, line=line, column=col))
                self._emit_exc_check(line, col)
                return dst
            if left.ir_type.is_numeric and right.ir_type.is_numeric:
                lf = self._cast_to_f64(left, line, col)
                rf = self._cast_to_f64(right, line, col)
                dst = self._cur_fn.new_slot("__fdiv", IRType.F64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.DIV_F64, dst=dst.index, args=(lf.index, rf.index), extra=self.filename, ir_type=IRType.F64, line=line, column=col))
                self._emit_exc_check(line, col)
                return dst
            raise JavNativeCompileError(f"Cannot divide {left.ir_type.value} by {right.ir_type.value}.", filename=self.filename, line=line, column=col)

        # Equality (preserving JAV rule: `true == 1` is FALSE!)
        if op in ("==", "!="):
            if left.ir_type == IRType.I64 and right.ir_type == IRType.I64:
                dst = self._cur_fn.new_slot("__cmp", IRType.BOOL)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.CMP_I64, dst=dst.index, args=(left.index, right.index), extra=op, ir_type=IRType.BOOL, line=line, column=col))
                return dst
            if left.ir_type.is_numeric and right.ir_type.is_numeric:
                lf = self._cast_to_f64(left, line, col)
                rf = self._cast_to_f64(right, line, col)
                dst = self._cur_fn.new_slot("__fcmp", IRType.BOOL)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.CMP_F64, dst=dst.index, args=(lf.index, rf.index), extra=op, ir_type=IRType.BOOL, line=line, column=col))
                return dst
            if left.ir_type == IRType.BOOL and right.ir_type == IRType.BOOL:
                dst = self._cur_fn.new_slot("__bcmp", IRType.BOOL)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.CMP_BOOL, dst=dst.index, args=(left.index, right.index), extra=op, ir_type=IRType.BOOL, line=line, column=col))
                return dst
            if left.ir_type == IRType.STR and right.ir_type == IRType.STR:
                eq = self._cur_fn.new_slot("__seq", IRType.BOOL)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.STR_EQ, dst=eq.index, args=(left.index, right.index), ir_type=IRType.BOOL, line=line, column=col))
                if op == "!=":
                    neq = self._cur_fn.new_slot("__sneq", IRType.BOOL)  # type: ignore[union-attr]
                    self._emit(IRInstr(op=IROp.NOT, dst=neq.index, args=(eq.index,), ir_type=IRType.BOOL, line=line, column=col))
                    return neq
                return eq
            if left.ir_type == IRType.NONE and right.ir_type == IRType.NONE:
                return self._emit_const(IRType.BOOL, op == "==", line=line, col=col)
            # Cross-category equality (e.g. `true == 1`, `nothing == 0`) is always False / != True
            return self._emit_const(IRType.BOOL, op == "!=", line=line, col=col)

        if op in ("<", "<=", ">", ">="):
            if left.ir_type == IRType.I64 and right.ir_type == IRType.I64:
                dst = self._cur_fn.new_slot("__cmp", IRType.BOOL)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.CMP_I64, dst=dst.index, args=(left.index, right.index), extra=op, ir_type=IRType.BOOL, line=line, column=col))
                return dst
            if left.ir_type.is_numeric and right.ir_type.is_numeric:
                lf = self._cast_to_f64(left, line, col)
                rf = self._cast_to_f64(right, line, col)
                dst = self._cur_fn.new_slot("__fcmp", IRType.BOOL)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.CMP_F64, dst=dst.index, args=(lf.index, rf.index), extra=op, ir_type=IRType.BOOL, line=line, column=col))
                return dst
            if left.ir_type == IRType.STR and right.ir_type == IRType.STR:
                diff = self._cur_fn.new_slot("__scmp", IRType.I64)  # type: ignore[union-attr]
                zero = self._emit_const(IRType.I64, 0, line=line, col=col)
                dst = self._cur_fn.new_slot("__sb", IRType.BOOL)     # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.STR_CMP, dst=diff.index, args=(left.index, right.index), ir_type=IRType.I64, line=line, column=col))
                self._emit(IRInstr(op=IROp.CMP_I64, dst=dst.index, args=(diff.index, zero.index), extra=op, ir_type=IRType.BOOL, line=line, column=col))
                return dst
            raise JavNativeCompileError(f"Cannot compare {left.ir_type.value} with {right.ir_type.value}.", filename=self.filename, line=line, column=col)

        if op in ("contains", "in", "not_in"):
            container, item = (left, right) if op == "contains" else (right, left)
            dst = self._cur_fn.new_slot("__has", IRType.BOOL)  # type: ignore[union-attr]
            if container.ir_type == IRType.STR and item.ir_type == IRType.STR:
                self._emit(IRInstr(op=IROp.STR_CONTAINS, dst=dst.index, args=(container.index, item.index), ir_type=IRType.BOOL, line=line, column=col))
            elif container.ir_type == IRType.LIST:
                self._emit(IRInstr(op=IROp.LIST_CONTAINS, dst=dst.index, args=(container.index, item.index), arg_types=(IRType.LIST, item.ir_type), ir_type=IRType.BOOL, line=line, column=col))
            elif container.ir_type == IRType.DICT:
                self._validate_dict_key_type(item.ir_type, line, col)
                self._emit(
                    IRInstr(
                        op=IROp.DICT_CONTAINS,
                        dst=dst.index,
                        args=(container.index, item.index),
                        arg_types=(IRType.DICT, item.ir_type),
                        extra=self.filename,
                        ir_type=IRType.BOOL,
                        line=line,
                        column=col,
                    )
                )
            else:
                self._unsupported(f"'{op}' on {container.ir_type.value}", line, col)
            if op == "not_in":
                neg = self._cur_fn.new_slot("__nhas", IRType.BOOL)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.NOT, dst=neg.index, args=(dst.index,), ir_type=IRType.BOOL, line=line, column=col))
                return neg
            return dst

        self._unsupported(f"operator '{op}'", line, col)

    def _lower_call(self, expr: CallExpr) -> IRSlot:
        line, col = expr.line, expr.column

        # Native stdlib call (`math.*`, `files.*`, `json.*`) or module-qualified call (`alias.fn(...)`)
        if isinstance(expr.callee, MemberExpr) and isinstance(expr.callee.target, Identifier):
            alias = expr.callee.target.name
            fn_name = expr.callee.name
            std_mod = self._stdlib_imports.get(alias)
            if std_mod is not None:
                # Special native OS thread spawn taking a function symbol directly
                if std_mod == "thread" and fn_name == "spawn":
                    if len(expr.arguments) not in (1, 2):
                        raise JavNativeCompileError(
                            "thread.spawn expects 1 or 2 arguments (worker function [, Sendable arg]).",
                            filename=self.filename,
                            line=line,
                            column=col,
                        )
                    worker_expr = expr.arguments[0]
                    if not isinstance(worker_expr, Identifier):
                        raise JavNativeCompileError(
                            "thread.spawn expects a named top-level function.",
                            filename=self.filename,
                            line=line,
                            column=col,
                        )
                    w_ir = self._local_fn_map.get(worker_expr.name)
                    w_sig = self._fn_sigs.get(w_ir) if w_ir else None
                    if w_sig is None:
                        raise JavNativeCompileError(
                            f"Unknown worker function '{worker_expr.name}' passed to thread.spawn.",
                            filename=self.filename,
                            line=line,
                            column=col,
                        )
                    spawn_args: tuple[int, ...] = ()
                    spawn_types: tuple[IRType, ...] = ()
                    if len(expr.arguments) == 2:
                        if len(w_sig.params) != 1:
                            raise JavNativeCompileError(
                                f"Worker '{worker_expr.name}' expects {len(w_sig.params)} arg(s), but 1 arg was passed to thread.spawn.",
                                filename=self.filename,
                                line=line,
                                column=col,
                            )
                        a_slot = self._lower_expr(expr.arguments[1])
                        spawn_args = (a_slot.index,)
                        spawn_types = (a_slot.ir_type,)
                    elif len(w_sig.params) != 0:
                        raise JavNativeCompileError(
                            f"Worker '{worker_expr.name}' expects {len(w_sig.params)} arg(s); pass the argument to thread.spawn.",
                            filename=self.filename,
                            line=line,
                            column=col,
                        )
                    dst = self._cur_fn.new_slot("__thr", IRType.THREAD)  # type: ignore[union-attr]
                    self._emit(
                        IRInstr(
                            op=IROp.THREAD_SPAWN,
                            dst=dst.index,
                            args=spawn_args,
                            arg_types=spawn_types,
                            extra=(w_sig.ir_name, w_sig.return_type.runtime_tag(), self.filename),
                            ir_type=IRType.THREAD,
                            line=line,
                            column=col,
                        )
                    )
                    self._emit_exc_check(line, col)
                    return dst
                spec = NATIVE_STDLIB_FUNCTIONS.get(std_mod, {}).get(fn_name)
                if spec is None:
                    raise JavNativeCompileError(
                        f"Native module '{std_mod}' does not provide '{fn_name}'.",
                        filename=self.filename,
                        line=line,
                        column=col,
                    )
                return self._emit_stdlib_call_ir(spec, expr.arguments, f"{std_mod}.{fn_name}", line, col)
            # Support method syntax on native thread sync, atomic, net, websocket, db, ipc, and gui handles
            # (including handles captured inside lexical closure cells!).
            _recv_t = (
                self._cell_vars[alias][1]
                if alias in self._cell_vars
                else (self._vars[alias].ir_type if alias in self._vars else None)
            )
            if _recv_t in (
                IRType.TMUTEX,
                IRType.TSEM,
                IRType.TCHAN,
                IRType.ATOMIC_I64,
                IRType.SOCKET,
                IRType.WS,
                IRType.DB,
                IRType.DB_STMT,
                IRType.IPC_PIPE,
                IRType.SHM,
                IRType.GUI_WINDOW,
                IRType.GUI_WIDGET,
                IRType.GUI_LAYOUT,
                IRType.GUI_CANVAS,
            ):
                recv_t = _recv_t
                method_map: dict[tuple[IRType, str], tuple[str, str]] = {
                    (IRType.TMUTEX, "acquire"): ("thread", "acquire"),
                    (IRType.TMUTEX, "try_acquire"): ("thread", "try_acquire"),
                    (IRType.TMUTEX, "release"): ("thread", "release"),
                    (IRType.TSEM, "acquire"): ("thread", "sem_acquire"),
                    (IRType.TSEM, "release"): ("thread", "sem_release"),
                    (IRType.TSEM, "available"): ("thread", "sem_available"),
                    (IRType.TCHAN, "send"): ("thread", "send"),
                    (IRType.TCHAN, "receive"): ("thread", "receive"),
                    (IRType.TCHAN, "try_receive"): ("thread", "try_receive"),
                    (IRType.TCHAN, "close"): ("thread", "close"),
                    (IRType.TCHAN, "is_closed"): ("thread", "is_closed"),
                    (IRType.ATOMIC_I64, "load"): ("atomic", "load"),
                    (IRType.ATOMIC_I64, "store"): ("atomic", "store"),
                    (IRType.ATOMIC_I64, "exchange"): ("atomic", "exchange"),
                    (IRType.ATOMIC_I64, "compare_exchange"): ("atomic", "compare_exchange"),
                    (IRType.ATOMIC_I64, "add"): ("atomic", "add"),
                    (IRType.ATOMIC_I64, "sub"): ("atomic", "sub"),
                    (IRType.SOCKET, "accept"): ("net", "accept"),
                    (IRType.SOCKET, "send"): ("net", "send"),
                    (IRType.SOCKET, "receive"): ("net", "receive"),
                    (IRType.SOCKET, "send_to"): ("net", "send_to"),
                    (IRType.SOCKET, "receive_from"): ("net", "receive_from"),
                    (IRType.SOCKET, "set_timeout"): ("net", "set_timeout"),
                    (IRType.SOCKET, "set_nonblocking"): ("net", "set_nonblocking"),
                    (IRType.SOCKET, "local_port"): ("net", "local_port"),
                    (IRType.SOCKET, "is_closed"): ("net", "is_closed"),
                    (IRType.SOCKET, "close"): ("net", "close"),
                    (IRType.SOCKET, "epoll_wait"): ("net", "epoll_wait"),
                    (IRType.WS, "send_text"): ("websocket", "send_text"),
                    (IRType.WS, "send_binary"): ("websocket", "send_binary"),
                    (IRType.WS, "ping"): ("websocket", "ping"),
                    (IRType.WS, "pong"): ("websocket", "pong"),
                    (IRType.WS, "receive"): ("websocket", "receive"),
                    (IRType.WS, "set_max_size"): ("websocket", "set_max_size"),
                    (IRType.WS, "close"): ("websocket", "close"),
                    (IRType.WS, "is_closed"): ("websocket", "is_closed"),
                    (IRType.DB, "execute"): ("database", "execute"),
                    (IRType.DB, "prepare"): ("database", "prepare"),
                    (IRType.DB, "query"): ("database", "query"),
                    (IRType.DB, "begin"): ("database", "begin"),
                    (IRType.DB, "commit"): ("database", "commit"),
                    (IRType.DB, "rollback"): ("database", "rollback"),
                    (IRType.DB, "busy_timeout"): ("database", "busy_timeout"),
                    (IRType.DB, "close"): ("database", "close"),
                    (IRType.DB, "is_closed"): ("database", "is_closed"),
                    (IRType.DB_STMT, "bind_i64"): ("database", "bind_i64"),
                    (IRType.DB_STMT, "bind_f64"): ("database", "bind_f64"),
                    (IRType.DB_STMT, "bind_text"): ("database", "bind_text"),
                    (IRType.DB_STMT, "bind_blob"): ("database", "bind_blob"),
                    (IRType.DB_STMT, "bind_null"): ("database", "bind_null"),
                    (IRType.DB_STMT, "execute"): ("database", "stmt_execute"),
                    (IRType.DB_STMT, "query"): ("database", "stmt_query"),
                    (IRType.DB_STMT, "reset"): ("database", "stmt_reset"),
                    (IRType.DB_STMT, "finalize"): ("database", "stmt_finalize"),
                    (IRType.IPC_PIPE, "write"): ("ipc", "pipe_write"),
                    (IRType.IPC_PIPE, "read"): ("ipc", "pipe_read"),
                    (IRType.IPC_PIPE, "close_read"): ("ipc", "pipe_close_read"),
                    (IRType.IPC_PIPE, "close_write"): ("ipc", "pipe_close_write"),
                    (IRType.IPC_PIPE, "close"): ("ipc", "pipe_close"),
                    (IRType.SHM, "size"): ("ipc", "shm_size"),
                    (IRType.SHM, "write_i64"): ("ipc", "shm_write_i64"),
                    (IRType.SHM, "read_i64"): ("ipc", "shm_read_i64"),
                    (IRType.SHM, "write_text"): ("ipc", "shm_write_text"),
                    (IRType.SHM, "read_text"): ("ipc", "shm_read_text"),
                    (IRType.SHM, "close"): ("ipc", "shm_close"),
                    # GUI Window
                    (IRType.GUI_WINDOW, "show"): ("gui", "win_show"),
                    (IRType.GUI_WINDOW, "hide"): ("gui", "win_hide"),
                    (IRType.GUI_WINDOW, "close"): ("gui", "win_close"),
                    (IRType.GUI_WINDOW, "destroy"): ("gui", "win_destroy"),
                    (IRType.GUI_WINDOW, "set_title"): ("gui", "win_set_title"),
                    (IRType.GUI_WINDOW, "get_title"): ("gui", "win_get_title"),
                    (IRType.GUI_WINDOW, "resize"): ("gui", "win_resize"),
                    (IRType.GUI_WINDOW, "size"): ("gui", "win_size"),
                    (IRType.GUI_WINDOW, "set_min_size"): ("gui", "win_set_min_size"),
                    (IRType.GUI_WINDOW, "set_max_size"): ("gui", "win_set_max_size"),
                    (IRType.GUI_WINDOW, "minimize"): ("gui", "win_minimize"),
                    (IRType.GUI_WINDOW, "maximize"): ("gui", "win_maximize"),
                    (IRType.GUI_WINDOW, "restore"): ("gui", "win_restore"),
                    (IRType.GUI_WINDOW, "fullscreen"): ("gui", "win_fullscreen"),
                    (IRType.GUI_WINDOW, "is_visible"): ("gui", "win_is_visible"),
                    (IRType.GUI_WINDOW, "dpi_scale"): ("gui", "win_dpi_scale"),
                    (IRType.GUI_WINDOW, "set_icon"): ("gui", "win_set_icon"),
                    (IRType.GUI_WINDOW, "set_content"): ("gui", "win_set_content"),
                    (IRType.GUI_WINDOW, "on_close"): ("gui", "win_on_close"),
                    (IRType.GUI_WINDOW, "on_resize"): ("gui", "win_on_resize"),
                    (IRType.GUI_WINDOW, "shortcut"): ("gui", "win_shortcut"),
                    (IRType.GUI_WINDOW, "add_menu"): ("gui", "win_add_menu"),
                    (IRType.GUI_WINDOW, "add_toolbar"): ("gui", "win_add_toolbar"),
                    # GUI Widget
                    (IRType.GUI_WIDGET, "destroy"): ("gui", "w_destroy"),
                    (IRType.GUI_WIDGET, "set_text"): ("gui", "w_set_text"),
                    (IRType.GUI_WIDGET, "get_text"): ("gui", "w_get_text"),
                    (IRType.GUI_WIDGET, "set_enabled"): ("gui", "w_set_enabled"),
                    (IRType.GUI_WIDGET, "is_enabled"): ("gui", "w_is_enabled"),
                    (IRType.GUI_WIDGET, "set_visible"): ("gui", "w_set_visible"),
                    (IRType.GUI_WIDGET, "set_checked"): ("gui", "w_set_checked"),
                    (IRType.GUI_WIDGET, "is_checked"): ("gui", "w_is_checked"),
                    (IRType.GUI_WIDGET, "set_value"): ("gui", "w_set_value"),
                    (IRType.GUI_WIDGET, "get_value"): ("gui", "w_get_value"),
                    (IRType.GUI_WIDGET, "set_range"): ("gui", "w_set_range"),
                    (IRType.GUI_WIDGET, "set_min_size"): ("gui", "w_set_min_size"),
                    (IRType.GUI_WIDGET, "set_max_size"): ("gui", "w_set_max_size"),
                    (IRType.GUI_WIDGET, "set_tooltip"): ("gui", "w_set_tooltip"),
                    (IRType.GUI_WIDGET, "focus"): ("gui", "w_focus"),
                    (IRType.GUI_WIDGET, "set_style"): ("gui", "w_set_style"),
                    (IRType.GUI_WIDGET, "set_accessible"): ("gui", "w_set_accessible"),
                    (IRType.GUI_WIDGET, "on_click"): ("gui", "w_on_click"),
                    (IRType.GUI_WIDGET, "on_change"): ("gui", "w_on_change"),
                    (IRType.GUI_WIDGET, "on_key_press"): ("gui", "w_on_key_press"),
                    (IRType.GUI_WIDGET, "on_key_release"): ("gui", "w_on_key_release"),
                    (IRType.GUI_WIDGET, "on_mouse_press"): ("gui", "w_on_mouse_press"),
                    (IRType.GUI_WIDGET, "on_mouse_release"): ("gui", "w_on_mouse_release"),
                    (IRType.GUI_WIDGET, "on_focus"): ("gui", "w_on_focus"),
                    (IRType.GUI_WIDGET, "on_blur"): ("gui", "w_on_blur"),
                    (IRType.GUI_WIDGET, "emit_click"): ("gui", "w_emit_click"),
                    (IRType.GUI_WIDGET, "add_item"): ("gui", "w_add_item"),
                    (IRType.GUI_WIDGET, "clear_items"): ("gui", "w_clear_items"),
                    (IRType.GUI_WIDGET, "item_count"): ("gui", "w_item_count"),
                    (IRType.GUI_WIDGET, "set_selected"): ("gui", "w_set_selected"),
                    (IRType.GUI_WIDGET, "get_selected"): ("gui", "w_get_selected"),
                    (IRType.GUI_WIDGET, "set_header"): ("gui", "table_set_header"),
                    (IRType.GUI_WIDGET, "set_cell"): ("gui", "table_set_cell"),
                    (IRType.GUI_WIDGET, "get_cell"): ("gui", "table_get_cell"),
                    (IRType.GUI_WIDGET, "set_child"): ("gui", "scroll_set_child"),
                    (IRType.GUI_WIDGET, "add_tab"): ("gui", "tabs_add_tab"),
                    (IRType.GUI_WIDGET, "add_action"): ("gui", "menu_add_action"),
                    (IRType.GUI_WIDGET, "add_tool"): ("gui", "toolbar_add_action"),
                    # GUI Layout
                    (IRType.GUI_LAYOUT, "add"): ("gui", "layout_add"),
                    (IRType.GUI_LAYOUT, "add_grid"): ("gui", "layout_add_grid"),
                    (IRType.GUI_LAYOUT, "place"): ("gui", "layout_place"),
                    (IRType.GUI_LAYOUT, "set_margins"): ("gui", "layout_set_margins"),
                    (IRType.GUI_LAYOUT, "set_spacing"): ("gui", "layout_set_spacing"),
                    # GUI Canvas
                    (IRType.GUI_CANVAS, "clear"): ("gui", "c_clear"),
                    (IRType.GUI_CANVAS, "draw_line"): ("gui", "c_line"),
                    (IRType.GUI_CANVAS, "draw_rect"): ("gui", "c_rect"),
                    (IRType.GUI_CANVAS, "draw_rounded_rect"): ("gui", "c_rounded_rect"),
                    (IRType.GUI_CANVAS, "draw_circle"): ("gui", "c_circle"),
                    (IRType.GUI_CANVAS, "draw_text"): ("gui", "c_text"),
                    (IRType.GUI_CANVAS, "draw_image"): ("gui", "c_image"),
                    (IRType.GUI_CANVAS, "save"): ("gui", "c_save"),
                    (IRType.GUI_CANVAS, "restore"): ("gui", "c_restore"),
                    (IRType.GUI_CANVAS, "translate"): ("gui", "c_translate"),
                    (IRType.GUI_CANVAS, "rotate"): ("gui", "c_rotate"),
                    (IRType.GUI_CANVAS, "scale"): ("gui", "c_scale"),
                    (IRType.GUI_CANVAS, "clip"): ("gui", "c_clip"),
                    (IRType.GUI_CANVAS, "render_png"): ("gui", "c_render_png"),
                }
                mapped = method_map.get((recv_t, fn_name))
                if mapped is not None:
                    mod_key, fn_key = mapped
                    spec = NATIVE_STDLIB_FUNCTIONS[mod_key][fn_key]
                    return self._emit_stdlib_call_ir(
                        spec,
                        [Identifier(name=alias, line=line, column=col), *expr.arguments],
                        f"{recv_t.value}.{fn_name}",
                        line,
                        col,
                    )
            exports = self._module_exports.get(alias)
            if exports is not None:
                ir_name = exports.get(fn_name)
                if ir_name is None or ir_name not in self._fn_sigs:
                    raise JavNativeCompileError(
                        f"Module '{alias}' does not export function '{fn_name}'.",
                        filename=self.filename,
                        line=line,
                        column=col,
                    )
                sig = self._fn_sigs[ir_name]
                args = [self._lower_expr(a) for a in expr.arguments]
                return self._emit_sig_call(sig, args, f"{alias}.{fn_name}", line, col)
            self._unsupported(f"method call '{alias}.{fn_name}'", line, col)

        if not isinstance(expr.callee, Identifier):
            self._unsupported("indirect function calls", line, col)

        name = expr.callee.name
        args = [self._lower_expr(a) for a in expr.arguments]

        # Supported built-in functions wired directly to libjav_rt.a
        if name == "length" and len(args) == 1:
            if args[0].ir_type == IRType.STR:
                dst = self._cur_fn.new_slot("__len", IRType.I64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.STR_LEN, dst=dst.index, args=(args[0].index,), ir_type=IRType.I64, line=line, column=col))
                return dst
            if args[0].ir_type == IRType.LIST:
                dst = self._cur_fn.new_slot("__len", IRType.I64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.LIST_LEN, dst=dst.index, args=(args[0].index,), ir_type=IRType.I64, line=line, column=col))
                return dst
            if args[0].ir_type == IRType.DICT:
                dst = self._cur_fn.new_slot("__len", IRType.I64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.DICT_LEN, dst=dst.index, args=(args[0].index,), ir_type=IRType.I64, line=line, column=col))
                return dst
        if name == "keys_of" and len(args) == 1 and args[0].ir_type == IRType.DICT:
            dst = self._cur_fn.new_slot("__keys", IRType.LIST)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.DICT_KEYS, dst=dst.index, args=(args[0].index,), ir_type=IRType.LIST, line=line, column=col))
            if isinstance(expr.arguments[0], Identifier) and expr.arguments[0].name in self._dict_key_types:
                self._slot_list_elem_type[dst.index] = self._dict_key_types[expr.arguments[0].name]
            elif args[0].index in self._slot_dict_key_type:
                self._slot_list_elem_type[dst.index] = self._slot_dict_key_type[args[0].index]
            return dst
        if name == "values_of" and len(args) == 1 and args[0].ir_type == IRType.DICT:
            dst = self._cur_fn.new_slot("__vals", IRType.LIST)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.DICT_VALUES, dst=dst.index, args=(args[0].index,), ir_type=IRType.LIST, line=line, column=col))
            if isinstance(expr.arguments[0], Identifier) and expr.arguments[0].name in self._dict_val_types:
                self._slot_list_elem_type[dst.index] = self._dict_val_types[expr.arguments[0].name]
            elif args[0].index in self._slot_dict_val_type:
                self._slot_list_elem_type[dst.index] = self._slot_dict_val_type[args[0].index]
            return dst
        if name == "has_key" and len(args) == 2 and args[0].ir_type == IRType.DICT:
            self._validate_dict_key_type(args[1].ir_type, expr.arguments[1].line, expr.arguments[1].column)
            dst = self._cur_fn.new_slot("__hkey", IRType.BOOL)  # type: ignore[union-attr]
            self._emit(
                IRInstr(
                    op=IROp.DICT_CONTAINS,
                    dst=dst.index,
                    args=(args[0].index, args[1].index),
                    arg_types=(IRType.DICT, args[1].ir_type),
                    extra=self.filename,
                    ir_type=IRType.BOOL,
                    line=line,
                    column=col,
                )
            )
            return dst
        if name == "to_text" and len(args) == 1:
            dst = self._cur_fn.new_slot("__txt", IRType.STR)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.TO_TEXT, dst=dst.index, args=(args[0].index,), arg_types=(args[0].ir_type,), ir_type=IRType.STR, line=line, column=col))
            return dst
        if name == "type_of" and len(args) == 1:
            dst = self._cur_fn.new_slot("__typ", IRType.STR)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.TYPE_OF, dst=dst.index, args=(args[0].index,), arg_types=(args[0].ir_type,), ir_type=IRType.STR, line=line, column=col))
            return dst
        if name == "to_bool" and len(args) == 1:
            return self._to_bool(args[0], line, col)
        if name == "abs_val" and len(args) == 1:
            if args[0].ir_type == IRType.I64:
                dst = self._cur_fn.new_slot("__abs", IRType.I64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.ABS_I64, dst=dst.index, args=(args[0].index,), ir_type=IRType.I64, line=line, column=col))
                return dst
            if args[0].ir_type == IRType.F64:
                dst = self._cur_fn.new_slot("__fabs", IRType.F64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.ABS_F64, dst=dst.index, args=(args[0].index,), ir_type=IRType.F64, line=line, column=col))
                return dst
        if name == "upper" and len(args) == 1 and args[0].ir_type == IRType.STR:
            dst = self._cur_fn.new_slot("__up", IRType.STR)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.STR_UPPER, dst=dst.index, args=(args[0].index,), ir_type=IRType.STR, line=line, column=col))
            return dst
        if name == "lower" and len(args) == 1 and args[0].ir_type == IRType.STR:
            dst = self._cur_fn.new_slot("__lo", IRType.STR)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.STR_LOWER, dst=dst.index, args=(args[0].index,), ir_type=IRType.STR, line=line, column=col))
            return dst
        if name == "trim" and len(args) == 1 and args[0].ir_type == IRType.STR:
            dst = self._cur_fn.new_slot("__tr", IRType.STR)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.STR_TRIM, dst=dst.index, args=(args[0].index,), ir_type=IRType.STR, line=line, column=col))
            return dst
        if name == "append" and len(args) == 2 and args[0].ir_type == IRType.LIST:
            self._emit(IRInstr(op=IROp.LIST_APPEND, args=(args[0].index, args[1].index), arg_types=(IRType.LIST, args[1].ir_type), line=line, column=col))
            if isinstance(expr.arguments[0], Identifier):
                self._list_elem_types.setdefault(expr.arguments[0].name, args[1].ir_type)
            return args[0]
        if name == "pop_item" and len(args) == 1 and args[0].ir_type == IRType.LIST:
            elem_t = IRType.I64
            if isinstance(expr.arguments[0], Identifier) and expr.arguments[0].name in self._list_elem_types:
                elem_t = self._list_elem_types[expr.arguments[0].name]
            dst = self._cur_fn.new_slot("__pop", elem_t)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.LIST_POP, dst=dst.index, args=(args[0].index,), extra=(elem_t.runtime_tag(), self.filename), ir_type=elem_t, line=line, column=col))
            return dst
        if name == "ask" and len(args) <= 1:
            prompt = args[0] if args else self._emit_const(IRType.STR, "", line=line, col=col)
            dst = self._cur_fn.new_slot("__ask", IRType.STR)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.ASK, dst=dst.index, args=(prompt.index,), ir_type=IRType.STR, line=line, column=col))
            return dst

        # Closure call (`inc()`, `add5(10)`)
        if name in self._closure_sigs and name in self._vars:
            p_types, ret_t = self._closure_sigs[name]
            if len(args) != len(p_types):
                raise JavNativeCompileError(
                    f"Closure '{name}' expects {len(p_types)} argument(s), got {len(args)}.",
                    filename=self.filename,
                    line=line,
                    column=col,
                )
            cast_args = [self._vars[name].index]
            for arg_s, exp_t in zip(args, p_types):
                if exp_t == IRType.F64 and arg_s.ir_type == IRType.I64:
                    arg_s = self._cast_to_f64(arg_s, line, col)
                cast_args.append(arg_s.index)
            dst = self._cur_fn.new_slot("__cl_ret", ret_t)  # type: ignore[union-attr]
            self._emit(IRInstr(op=IROp.CALL_CLOSURE, dst=dst.index, args=tuple(cast_args), ir_type=ret_t, line=line, column=col))
            self._emit_exc_check(line, col)
            return dst

        target_ir = self._local_fn_map.get(name)
        sig = self._fn_sigs.get(target_ir) if target_ir else None
        if sig is None:
            self._unsupported(f"built-in or unknown function '{name}'", line, col)

        return self._emit_sig_call(sig, args, name, line, col)

    def _emit_stdlib_call_ir(
        self,
        spec: NativeStdlibFn,
        arg_exprs: list[Expr],
        display_name: str,
        line: int,
        col: int,
    ) -> IRSlot:
        min_a = spec.min_args if spec.min_args is not None else len(spec.param_types)
        max_a = len(spec.param_types) + (1 if spec.uses_box_val and not spec.c_symbol.startswith("jav_rt_gui_") else 0)
        if not (min_a <= len(arg_exprs) <= max_a):
            raise JavNativeCompileError(
                f"Function '{display_name}' expects {min_a}..{max_a} argument(s), got {len(arg_exprs)}.",
                filename=self.filename,
                line=line,
                column=col,
            )
        arg_slots: list[IRSlot] = []
        for idx, a in enumerate(arg_exprs):
            exp_t = spec.param_types[idx] if idx < len(spec.param_types) else None
            if (
                exp_t == IRType.CLOSURE
                and isinstance(a, Identifier)
                and a.name not in self._vars
                and a.name in self._local_fn_map
            ):
                target_ir = self._local_fn_map[a.name]
                wrap_name = f"__jav_clwrap_{target_ir}"
                if not any(f.name == wrap_name for f in self.ir_module.functions):
                    sig = self._fn_sigs[target_ir]
                    wrap_fn = IRFunction(
                        name=wrap_name,
                        params=[IRSlot(0, "__cl", IRType.CLOSURE)],
                        return_type=IRType.I64,
                        is_entry=False,
                        filename=self.filename,
                        line=line,
                    )
                    wrap_fn.next_slot = 1
                    wb = BasicBlock(label="entry")
                    call_ret = wrap_fn.new_slot("__wr", sig.return_type)
                    wb.instructions.append(
                        IRInstr(
                            op=IROp.CALL,
                            dst=call_ret.index,
                            args=(),
                            extra=target_ir,
                            ir_type=sig.return_type,
                            line=line,
                            column=col,
                        )
                    )
                    zero_s = wrap_fn.new_slot("__wz", IRType.I64)
                    wb.instructions.append(
                        IRInstr(op=IROp.CONST, dst=zero_s.index, extra=0, ir_type=IRType.I64, line=line, column=col)
                    )
                    wb.instructions.append(
                        IRInstr(op=IROp.RET, args=(zero_s.index,), ir_type=IRType.I64, line=line, column=col)
                    )
                    wrap_fn.blocks.append(wb)
                    self.ir_module.functions.append(wrap_fn)
                cl_slot = self._cur_fn.new_slot("__cl_fn", IRType.CLOSURE)  # type: ignore[union-attr]
                self._emit(
                    IRInstr(
                        op=IROp.CLOSURE_NEW,
                        dst=cl_slot.index,
                        extra=(wrap_name, 0),
                        ir_type=IRType.CLOSURE,
                        line=line,
                        column=col,
                    )
                )
                arg_slots.append(cl_slot)
            else:
                arg_slots.append(self._lower_expr(a))

        # Supply optional defaults
        if spec.c_symbol == "jav_rt_math_round" and len(arg_slots) == 1:
            arg_slots.append(self._emit_const(IRType.I64, 0, line=line, col=col))
        elif spec.c_symbol == "jav_rt_json_stringify" and len(arg_slots) == 1:
            arg_slots.append(self._emit_const(IRType.I64, 0, line=line, col=col))
        elif spec.c_symbol == "jav_rt_json_write_file" and len(arg_slots) == 2:
            arg_slots.append(self._emit_const(IRType.I64, 2, line=line, col=col))
        elif spec.c_symbol == "jav_rt_time_formatted_utc" and len(arg_slots) == 0:
            arg_slots.append(self._emit_const(IRType.STR, "%Y-%m-%d %H:%M:%S UTC", line=line, col=col))
        elif spec.c_symbol == "jav_rt_channel_new" and len(arg_slots) == 0:
            arg_slots.append(self._emit_const(IRType.I64, 0, line=line, col=col))
        elif spec.c_symbol == "jav_rt_sem_new" and len(arg_slots) == 0:
            arg_slots.append(self._emit_const(IRType.I64, 1, line=line, col=col))
        elif spec.c_symbol == "jav_rt_tsem_new" and len(arg_slots) == 0:
            arg_slots.append(self._emit_const(IRType.I64, 1, line=line, col=col))
        elif spec.c_symbol == "jav_rt_atomic_i64_new" and len(arg_slots) == 0:
            arg_slots.append(self._emit_const(IRType.I64, 0, line=line, col=col))
        elif spec.c_symbol == "jav_rt_net_tcp_server" and len(arg_slots) == 2:
            arg_slots.append(self._emit_const(IRType.I64, 16, line=line, col=col))
        elif spec.c_symbol in ("jav_rt_net_tcp_connect", "jav_rt_net_async_connect") and len(arg_slots) == 2:
            arg_slots.append(self._emit_const(IRType.F64, 10.0, line=line, col=col))
        elif spec.c_symbol == "jav_rt_net_tls_connect":
            if len(arg_slots) == 2:
                arg_slots.append(self._emit_const(IRType.F64, 10.0, line=line, col=col))
            if len(arg_slots) == 3:
                arg_slots.append(self._emit_const(IRType.STR, "", line=line, col=col))
        elif spec.c_symbol == "jav_rt_net_udp_socket":
            if len(arg_slots) == 0:
                arg_slots.append(self._emit_const(IRType.STR, "127.0.0.1", line=line, col=col))
            if len(arg_slots) == 1:
                arg_slots.append(self._emit_const(IRType.I64, 0, line=line, col=col))
        elif spec.c_symbol in ("jav_rt_net_accept", "jav_rt_net_async_accept", "jav_rt_ipc_unix_connect", "jav_rt_ws_accept") and len(arg_slots) == 1:
            arg_slots.append(self._emit_const(IRType.F64, 10.0, line=line, col=col))
        elif spec.c_symbol in ("jav_rt_net_receive", "jav_rt_net_receive_from", "jav_rt_net_async_receive", "jav_rt_pipe_read") and len(arg_slots) == 1:
            arg_slots.append(self._emit_const(IRType.I64, 4096, line=line, col=col))
        elif spec.c_symbol == "jav_rt_net_epoll_wait" and len(arg_slots) == 2:
            arg_slots.append(self._emit_const(IRType.I64, -1, line=line, col=col))
        elif spec.c_symbol == "jav_rt_ws_connect":
            if len(arg_slots) == 1:
                arg_slots.append(self._emit_const(IRType.STR, "", line=line, col=col))
            if len(arg_slots) == 2:
                arg_slots.append(self._emit_const(IRType.F64, 10.0, line=line, col=col))
        elif spec.c_symbol in ("jav_rt_ws_ping", "jav_rt_ws_pong") and len(arg_slots) == 1:
            arg_slots.append(self._emit_const(IRType.STR, "", line=line, col=col))
        elif spec.c_symbol == "jav_rt_ws_close" and len(arg_slots) == 1:
            arg_slots.append(self._emit_const(IRType.I64, 1000, line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_poll" and len(arg_slots) == 0:
            arg_slots.append(self._emit_const(IRType.I64, 10, line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_create_window":
            if len(arg_slots) == 1:
                arg_slots.append(self._emit_const(IRType.I64, 800, line=line, col=col))
            if len(arg_slots) == 2:
                arg_slots.append(self._emit_const(IRType.I64, 600, line=line, col=col))
            if len(arg_slots) == 3:
                arg_slots.append(self._emit_const(IRType.I64, 1, line=line, col=col))
        elif spec.c_symbol in (
            "jav_rt_gui_label", "jav_rt_gui_button", "jav_rt_gui_input", "jav_rt_gui_textarea",
            "jav_rt_gui_checkbox", "jav_rt_gui_radio", "jav_rt_gui_image", "jav_rt_gui_separator",
            "jav_rt_gui_menu", "jav_rt_gui_toolbar",
        ) and len(arg_slots) == 0:
            arg_slots.append(self._emit_const(IRType.STR, "", line=line, col=col))
        elif spec.c_symbol in ("jav_rt_gui_slider", "jav_rt_gui_progress"):
            if len(arg_slots) == 0:
                arg_slots.append(self._emit_const(IRType.I64, 0, line=line, col=col))
            if len(arg_slots) == 1:
                arg_slots.append(self._emit_const(IRType.I64, 100, line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_table":
            if len(arg_slots) == 0:
                arg_slots.append(self._emit_const(IRType.I64, 0, line=line, col=col))
            if len(arg_slots) == 1:
                arg_slots.append(self._emit_const(IRType.I64, 0, line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_canvas":
            if len(arg_slots) == 0:
                arg_slots.append(self._emit_const(IRType.I64, 400, line=line, col=col))
            if len(arg_slots) == 1:
                arg_slots.append(self._emit_const(IRType.I64, 300, line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_canvas_clear" and len(arg_slots) == 1:
            arg_slots.append(self._emit_const(IRType.STR, "#ffffff", line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_canvas_line" and len(arg_slots) == 6:
            arg_slots.append(self._emit_const(IRType.F64, 2.0, line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_canvas_text":
            if len(arg_slots) == 4:
                arg_slots.append(self._emit_const(IRType.STR, "#111111", line=line, col=col))
            if len(arg_slots) == 5:
                arg_slots.append(self._emit_const(IRType.F64, 14.0, line=line, col=col))
        elif spec.c_symbol in ("jav_rt_gui_vertical", "jav_rt_gui_horizontal", "jav_rt_gui_grid"):
            if len(arg_slots) == 0:
                arg_slots.append(self._emit_const(IRType.I64, 8, line=line, col=col))
            if len(arg_slots) == 1:
                arg_slots.append(self._emit_const(IRType.I64, 12, line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_layout_add" and len(arg_slots) == 2:
            arg_slots.append(self._emit_const(IRType.I64, 0, line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_w_set_accessible" and len(arg_slots) == 3:
            arg_slots.append(self._emit_const(IRType.STR, "", line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_menu_add_action":
            if len(arg_slots) == 2:
                arg_slots.append(self._emit_const(IRType.STR, "", line=line, col=col))
            if len(arg_slots) == 3:
                arg_slots.append(self._emit_const(IRType.NONE, None, line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_toolbar_add_action" and len(arg_slots) == 2:
            arg_slots.append(self._emit_const(IRType.NONE, None, line=line, col=col))
        elif spec.c_symbol in ("jav_rt_gui_open_file", "jav_rt_gui_save_file"):
            if len(arg_slots) == 0:
                arg_slots.append(self._emit_const(IRType.NONE, None, line=line, col=col))
            if len(arg_slots) == 1:
                arg_slots.append(self._emit_const(IRType.STR, "Select File", line=line, col=col))
            if len(arg_slots) == 2:
                arg_slots.append(self._emit_const(IRType.STR, "", line=line, col=col))
        elif spec.c_symbol == "jav_rt_gui_pick_dir":
            if len(arg_slots) == 0:
                arg_slots.append(self._emit_const(IRType.NONE, None, line=line, col=col))
            if len(arg_slots) == 1:
                arg_slots.append(self._emit_const(IRType.STR, "Select Directory", line=line, col=col))
        elif spec.c_symbol in ("jav_rt_gui_message", "jav_rt_gui_confirm") and len(arg_slots) == 2:
            arg_slots.insert(0, self._emit_const(IRType.NONE, None, line=line, col=col))
        elif spec.c_symbol == "jav_rt_ptr_read_text" and len(arg_slots) == 1:
            arg_slots.append(self._emit_const(IRType.I64, 0, line=line, col=col))
        elif spec.c_symbol == "jav_rt_env_get" and len(arg_slots) == 1:
            arg_slots.append(self._emit_const(IRType.STR, "", line=line, col=col))
        elif spec.c_symbol == "jav_rt_proc_run":
            if len(arg_slots) == 1:
                empty_l = self._cur_fn.new_slot("__pargs", IRType.LIST)  # type: ignore[union-attr]
                zero_c = self._emit_const(IRType.I64, 0, line=line, col=col)
                self._emit(IRInstr(op=IROp.LIST_NEW, dst=empty_l.index, args=(zero_c.index,), ir_type=IRType.LIST, line=line, column=col))
                arg_slots.append(empty_l)
            if len(arg_slots) == 2:
                arg_slots.append(self._emit_const(IRType.F64, 30.0, line=line, col=col))
        elif spec.c_symbol in ("jav_rt_http_get", "jav_rt_http_get_async"):
            if len(arg_slots) == 1:
                arg_slots.append(self._emit_const(IRType.NONE, None, line=line, col=col))
            if len(arg_slots) == 2:
                arg_slots.append(self._emit_const(IRType.F64, 10.0, line=line, col=col))
        elif spec.c_symbol in ("jav_rt_http_post", "jav_rt_http_post_async", "jav_rt_http_post_json"):
            if len(arg_slots) == 2:
                arg_slots.append(self._emit_const(IRType.NONE, None, line=line, col=col))
            if len(arg_slots) == 3:
                arg_slots.append(self._emit_const(IRType.F64, 10.0, line=line, col=col))

        # Cast numeric args to F64 when required by C signature
        if not spec.uses_box_val:
            casted: list[IRSlot] = []
            for s, exp_t in zip(arg_slots, spec.param_types):
                if exp_t == IRType.F64 and s.ir_type == IRType.I64:
                    s = self._cast_to_f64(s, line, col)
                casted.append(s)
            arg_slots = casted

        ret_t = spec.return_type
        if spec.c_symbol == "jav_rt_random_choice":
            if isinstance(arg_exprs[0], Identifier) and arg_exprs[0].name in self._list_elem_types:
                ret_t = self._list_elem_types[arg_exprs[0].name]
            elif arg_slots[0].index in self._slot_list_elem_type:
                ret_t = self._slot_list_elem_type[arg_slots[0].index]
        if spec.has_expected_tag and self._pending_type_hint is not None:
            ret_t = self._pending_type_hint

        dst = self._cur_fn.new_slot("__std", ret_t)  # type: ignore[union-attr]
        self._emit(
            IRInstr(
                op=IROp.STDLIB_CALL,
                dst=dst.index,
                args=tuple(s.index for s in arg_slots),
                arg_types=tuple(s.ir_type for s in arg_slots),
                extra=(spec, self.filename),
                ir_type=ret_t,
                line=line,
                column=col,
            )
        )
        self._emit_exc_check(line, col)

        # Propagate HTTP response dict field types automatically (`status`, `ok`, `body`, `headers`, `url`)
        http_fields = {
            "status": IRType.I64,
            "ok": IRType.BOOL,
            "body": IRType.STR,
            "headers": IRType.DICT,
            "url": IRType.STR,
        }
        if spec.c_symbol in ("jav_rt_http_get", "jav_rt_http_post", "jav_rt_http_post_json"):
            self._slot_dict_fields[dst.index] = dict(http_fields)
        elif spec.c_symbol in ("jav_rt_http_get_async", "jav_rt_http_post_async"):
            self._slot_task_result_type[dst.index] = IRType.DICT
            self._slot_task_dict_fields[dst.index] = dict(http_fields)
        elif spec.c_symbol == "jav_rt_sleep_async":
            self._slot_task_result_type[dst.index] = IRType.NONE
        elif spec.c_symbol in ("jav_rt_channel_send", "jav_rt_mutex_lock", "jav_rt_sem_acquire"):
            self._slot_task_result_type[dst.index] = IRType.BOOL
        elif spec.c_symbol == "jav_rt_channel_receive":
            self._slot_task_result_type[dst.index] = self._pending_type_hint or IRType.I64
        elif spec.c_symbol == "jav_rt_os_stat":
            self._slot_dict_fields[dst.index] = {
                "exists": IRType.BOOL,
                "is_file": IRType.BOOL,
                "is_dir": IRType.BOOL,
                "size": IRType.I64,
                "mtime": IRType.I64,
            }
        elif spec.c_symbol == "jav_rt_proc_run":
            self._slot_dict_fields[dst.index] = {
                "exit_code": IRType.I64,
                "stdout": IRType.STR,
                "stderr": IRType.STR,
                "timed_out": IRType.BOOL,
            }
        elif spec.c_symbol == "jav_rt_system_info":
            self._slot_dict_fields[dst.index] = {
                "os": IRType.STR,
                "arch": IRType.STR,
                "abi": IRType.STR,
                "hostname": IRType.STR,
                "cpu_count": IRType.I64,
                "page_size": IRType.I64,
                "pid": IRType.I64,
                "cwd": IRType.STR,
            }
        elif spec.c_symbol == "jav_rt_tchan_try_receive":
            self._slot_dict_fields[dst.index] = {
                "ok": IRType.BOOL,
                "value": self._pending_type_hint or IRType.I64,
            }
        elif spec.c_symbol == "jav_rt_net_receive_from":
            self._slot_dict_fields[dst.index] = {
                "data": IRType.STR,
                "host": IRType.STR,
                "port": IRType.I64,
            }
        elif spec.c_symbol == "jav_rt_ws_receive":
            self._slot_dict_fields[dst.index] = {
                "type": IRType.STR,
                "data": IRType.STR,
                "code": IRType.I64,
            }
        elif spec.c_symbol in ("jav_rt_net_async_connect", "jav_rt_net_async_accept"):
            self._slot_task_result_type[dst.index] = IRType.SOCKET
        elif spec.c_symbol == "jav_rt_net_async_send":
            self._slot_task_result_type[dst.index] = IRType.I64
        elif spec.c_symbol == "jav_rt_net_async_receive":
            self._slot_task_result_type[dst.index] = IRType.STR
        elif spec.c_symbol in ("jav_rt_db_query", "jav_rt_stmt_query"):
            self._slot_list_elem_type[dst.index] = IRType.DICT
        elif spec.c_symbol == "jav_rt_gui_win_size":
            self._slot_dict_fields[dst.index] = {"width": IRType.I64, "height": IRType.I64}

        # Typed JSON literal inference: `json.parse('{"name": "Javed", "age": 16}')`
        if spec.c_symbol == "jav_rt_json_parse_val" and arg_exprs and isinstance(arg_exprs[0], LiteralExpr) and isinstance(arg_exprs[0].value, str):
            import json as _json
            try:
                sample = _json.loads(arg_exprs[0].value)
                if isinstance(sample, dict):
                    fields, children = self._infer_json_dict_schema(sample)
                    self._slot_dict_fields[dst.index] = fields
                    if children:
                        self._slot_dict_child_fields[dst.index] = children
            except (ValueError, TypeError):
                pass
        return dst

    def _infer_json_dict_schema(self, obj: dict[str, object]) -> tuple[dict[str, IRType], dict[str, dict[str, IRType]]]:
        fields: dict[str, IRType] = {}
        children: dict[str, dict[str, IRType]] = {}
        for k, v in obj.items():
            if isinstance(v, bool):
                fields[k] = IRType.BOOL
            elif isinstance(v, int):
                fields[k] = IRType.I64
            elif isinstance(v, float):
                fields[k] = IRType.F64
            elif isinstance(v, str):
                fields[k] = IRType.STR
            elif v is None:
                fields[k] = IRType.NONE
            elif isinstance(v, list):
                fields[k] = IRType.LIST
            elif isinstance(v, dict):
                fields[k] = IRType.DICT
                sub_f, _ = self._infer_json_dict_schema(v)
                children[k] = sub_f
        return fields, children

    def _find_free_vars(self, fn_stmt: FunctionStmt, outer_names: set[str]) -> list[str]:
        """Collect variable names referenced in `fn_stmt.body` from enclosing scope."""
        locals_set = set(fn_stmt.params)
        free_order: list[str] = []
        free_seen: set[str] = set()

        def _visit_expr(e: Expr) -> None:
            if isinstance(e, Identifier):
                if e.name in outer_names and e.name not in locals_set and e.name not in free_seen:
                    free_seen.add(e.name)
                    free_order.append(e.name)
            elif isinstance(e, BinaryExpr):
                _visit_expr(e.left)
                _visit_expr(e.right)
            elif isinstance(e, UnaryExpr):
                _visit_expr(e.operand)
            elif isinstance(e, CallExpr):
                _visit_expr(e.callee)
                for a in e.arguments:
                    _visit_expr(a)
            elif isinstance(e, ListExpr):
                for el in e.elements:
                    _visit_expr(el)
            elif isinstance(e, DictExpr):
                for en in e.entries:
                    _visit_expr(en.key)
                    _visit_expr(en.value)
            elif isinstance(e, IndexExpr):
                _visit_expr(e.target)
                _visit_expr(e.index)
            elif isinstance(e, MemberExpr):
                _visit_expr(e.target)

        def _visit_stmt(s: Statement) -> None:
            if isinstance(s, SetStmt):
                _visit_expr(s.value)
                if isinstance(s.target, Identifier):
                    # If referencing an outer variable for mutation, capture it!
                    if s.target.name in outer_names and s.target.name not in locals_set and s.target.name not in free_seen:
                        free_seen.add(s.target.name)
                        free_order.append(s.target.name)
                    elif s.target.name not in outer_names:
                        locals_set.add(s.target.name)
                elif isinstance(s.target, (IndexExpr, MemberExpr)):
                    _visit_expr(s.target)
            elif isinstance(s, ShowStmt):
                for e in s.expressions:
                    _visit_expr(e)
            elif isinstance(s, ReturnStmt) and s.value is not None:
                _visit_expr(s.value)
            elif isinstance(s, ExprStmt):
                _visit_expr(s.expression)
            elif isinstance(s, IfStmt):
                _visit_expr(s.condition)
                for b in s.then_body:
                    _visit_stmt(b)
                for eb in s.elif_branches:
                    _visit_expr(eb.condition)
                    for b in eb.body:
                        _visit_stmt(b)
                for b in s.else_body:
                    _visit_stmt(b)
            elif isinstance(s, (RepeatStmt, WhileStmt)):
                if isinstance(s, WhileStmt):
                    _visit_expr(s.condition)
                else:
                    _visit_expr(s.count)
                for b in s.body:
                    _visit_stmt(b)
            elif isinstance(s, ForEachStmt):
                _visit_expr(s.iterable)
                locals_set.add(s.variable)
                for b in s.body:
                    _visit_stmt(b)
            elif isinstance(s, TryStmt):
                for b in s.try_body:
                    _visit_stmt(b)
                if s.error_name:
                    locals_set.add(s.error_name)
                for b in s.catch_body:
                    _visit_stmt(b)
            elif isinstance(s, FailStmt):
                _visit_expr(s.message)
            elif isinstance(s, FunctionStmt):
                locals_set.add(s.name)
                for b in s.body:
                    _visit_stmt(b)

        for st in fn_stmt.body:
            _visit_stmt(st)
        return free_order

    def _lower_nested_closure(self, stmt: FunctionStmt) -> None:
        """Lower a nested function into a native `JavClosure` with mutable `JavCell` captures."""
        assert self._cur_fn is not None and self._cur_blk is not None
        line, col = stmt.line, stmt.column
        outer_names = set(self._vars.keys()) | set(self._cell_vars.keys())
        free_vars = self._find_free_vars(stmt, outer_names)

        # Promote captured variables in outer scope to shared `JavCell` boxes
        cap_cells: list[tuple[str, IRSlot, IRType]] = []
        for fv in free_vars:
            if fv in self._cell_vars:
                cslot, inner_t = self._cell_vars[fv]
                cap_cells.append((fv, cslot, inner_t))
            else:
                orig_slot = self._vars[fv]
                inner_t = orig_slot.ir_type
                cslot = self._cur_fn.new_slot(f"__cell_{fv}", IRType.CELL)
                self._emit(
                    IRInstr(
                        op=IROp.CELL_NEW,
                        dst=cslot.index,
                        args=(orig_slot.index,),
                        arg_types=(inner_t,),
                        ir_type=IRType.CELL,
                        line=line,
                        column=col,
                    )
                )
                self._cell_vars[fv] = (cslot, inner_t)
                cap_cells.append((fv, cslot, inner_t))

        # Parameter & return types for closure body
        p_types: list[IRType] = []
        for pname in stmt.params:
            ann = (stmt.param_types or {}).get(pname)
            ir_t = map_annotation_to_ir(ann) if ann else IRType.I64
            if ir_t is None:
                self._unsupported(f"closure parameter type '{ann}'", line, col)
            p_types.append(ir_t)

        if stmt.return_type is not None:
            ret_t = map_annotation_to_ir(stmt.return_type) or IRType.I64
        else:
            # Infer return type with captured types visible
            cap_env = {fv: it for fv, _, it in cap_cells}
            sig_tmp = _FnSig(stmt.name, stmt.name, list(stmt.params), p_types, IRType.I64, stmt, self.filename)
            saved_env = dict(sig_tmp.param_types)
            _ = saved_env
            ret_t = self._infer_closure_return_type(stmt, dict(zip(stmt.params, p_types)) | cap_env)

        self._closure_counter += 1
        cl_ir_name = f"__closure_{self._closure_counter}"

        # Save outer builder state
        saved_state = (
            self._cur_fn,
            self._cur_blk,
            self._cur_fn_exc_blk,
            dict(self._vars),
            dict(self._cell_vars),
            dict(self._closure_sigs),
            list(self._loops),
            list(self._exc_targets),
        )

        # Build closure IR function: hidden arg0 = `__cl_env: closure`
        cl_fn = IRFunction(name=cl_ir_name, return_type=ret_t, filename=self.filename, line=line)
        self.ir_module.functions.append(cl_fn)
        self._cur_fn = cl_fn
        self._cur_blk = cl_fn.new_block("entry")
        self._cur_fn_exc_blk = None
        self._vars = {}
        self._cell_vars = {}
        self._loops = []
        self._exc_targets = []

        env_param = cl_fn.new_slot("__cl_env", IRType.CLOSURE)
        cl_fn.params.append(env_param)
        for pname, pt in zip(stmt.params, p_types):
            ps = cl_fn.new_slot(pname, pt)
            cl_fn.params.append(ps)
            self._vars[pname] = ps

        for idx, (fv, _, inner_t) in enumerate(cap_cells):
            cs = cl_fn.new_slot(f"__cap_{fv}", IRType.CELL)
            self._emit(
                IRInstr(
                    op=IROp.CLOSURE_GET_ENV,
                    dst=cs.index,
                    args=(env_param.index,),
                    extra=idx,
                    ir_type=IRType.CELL,
                    line=line,
                    column=col,
                )
            )
            self._cell_vars[fv] = (cs, inner_t)

        for st in stmt.body:
            if self._cur_blk.is_terminated:
                break
            self._lower_stmt(st)

        if not self._cur_blk.is_terminated:
            rv = self._emit_default_ret_val(ret_t, line, col)
            self._emit(IRInstr(op=IROp.RET, args=(rv.index,), ir_type=ret_t, line=line, column=col))

        if self._cur_fn_exc_blk is not None:
            self._cur_blk = self._cur_fn_exc_blk
            if not self._cur_blk.is_terminated:
                rv = self._emit_default_ret_val(ret_t, line, col)
                self._emit(IRInstr(op=IROp.RET, args=(rv.index,), ir_type=ret_t, line=line, column=col))

        # Restore outer state and construct closure object
        (
            self._cur_fn,
            self._cur_blk,
            self._cur_fn_exc_blk,
            self._vars,
            self._cell_vars,
            self._closure_sigs,
            self._loops,
            self._exc_targets,
        ) = saved_state

        cl_slot = self._cur_fn.new_slot(stmt.name, IRType.CLOSURE)
        self._emit(
            IRInstr(
                op=IROp.CLOSURE_NEW,
                dst=cl_slot.index,
                extra=(cl_ir_name, len(cap_cells)),
                ir_type=IRType.CLOSURE,
                line=line,
                column=col,
            )
        )
        for idx, (_, cslot, _) in enumerate(cap_cells):
            self._emit(
                IRInstr(
                    op=IROp.CLOSURE_SET_ENV,
                    args=(cl_slot.index, cslot.index),
                    arg_types=(IRType.CLOSURE, IRType.CELL),
                    extra=idx,
                    line=line,
                    column=col,
                )
            )
        self._vars[stmt.name] = cl_slot
        self._closure_sigs[stmt.name] = (p_types, ret_t)

    def _infer_closure_return_type(self, fn_stmt: FunctionStmt, env: dict[str, IRType]) -> IRType:
        def _quick(e: Expr) -> IRType | None:
            if isinstance(e, Identifier):
                return env.get(e.name)
            if isinstance(e, LiteralExpr):
                return self._quick_expr_type(e)
            if isinstance(e, BinaryExpr):
                if e.operator in ("==", "!=", "<", "<=", ">", ">=", "and", "or", "contains", "in", "not_in"):
                    return IRType.BOOL
                if e.operator == "/":
                    return IRType.F64
                lt, rt = _quick(e.left), _quick(e.right)
                if e.operator == "+" and (lt == IRType.STR or rt == IRType.STR):
                    return IRType.STR
                if lt == IRType.F64 or rt == IRType.F64:
                    return IRType.F64
                if lt == IRType.I64 and rt == IRType.I64:
                    return IRType.I64
            return self._quick_expr_type(e)

        found: set[IRType] = set()
        for s in fn_stmt.body:
            if isinstance(s, ReturnStmt):
                if s.value is None:
                    found.add(IRType.NONE)
                else:
                    rt = _quick(s.value)
                    if rt is not None:
                        found.add(rt)
        if not found:
            return IRType.NONE
        if IRType.STR in found:
            return IRType.STR
        if IRType.F64 in found:
            return IRType.F64
        return next(iter(found))

    def _emit_sig_call(self, sig: _FnSig, args: list[IRSlot], display_name: str, line: int, col: int) -> IRSlot:
        if len(args) != len(sig.params):
            raise JavNativeCompileError(
                f"Function '{display_name}' expects {len(sig.params)} argument(s), got {len(args)}.",
                filename=self.filename,
                line=line,
                column=col,
            )

        cast_args: list[int] = []
        for idx, (arg_s, exp_t) in enumerate(zip(args, sig.param_types)):
            if exp_t == IRType.F64 and arg_s.ir_type == IRType.I64:
                arg_s = self._cast_to_f64(arg_s, line, col)
            elif arg_s.ir_type != exp_t:
                raise JavNativeCompileError(
                    f"Argument {idx + 1} for '{display_name}' expects {exp_t.value}, got {arg_s.ir_type.value}.",
                    filename=self.filename,
                    line=line,
                    column=col,
                )
            cast_args.append(arg_s.index)

        dst = self._cur_fn.new_slot("__ret", sig.return_type)  # type: ignore[union-attr]
        self._emit(IRInstr(op=IROp.CALL, dst=dst.index, args=tuple(cast_args), extra=sig.ir_name, ir_type=sig.return_type, line=line, column=col))
        self._emit_exc_check(line, col)
        if sig.is_async:
            self._slot_task_result_type[dst.index] = sig.async_result_type
            if sig.async_result_dict_fields:
                self._slot_task_dict_fields[dst.index] = dict(sig.async_result_dict_fields)
        return dst

    def _validate_dict_key_type(self, key_type: IRType, line: int, col: int) -> None:
        if key_type in (IRType.LIST, IRType.DICT):
            raise JavNativeCompileError(
                f"Dictionary key must be text, number, decimal, bool, or nothing — got {key_type.value}.",
                filename=self.filename,
                line=line,
                column=col,
            )

    def _record_dict_write(self, target_expr: Expr, slot_idx: int, key_type: IRType, key_expr: Expr, val_type: IRType) -> None:
        self._slot_dict_key_type.setdefault(slot_idx, key_type)
        self._slot_dict_val_type.setdefault(slot_idx, val_type)
        fields = self._slot_dict_fields.setdefault(slot_idx, {})
        if isinstance(key_expr, LiteralExpr) and isinstance(key_expr.value, str):
            fields[key_expr.value] = val_type
        if isinstance(target_expr, Identifier):
            self._dict_key_types.setdefault(target_expr.name, key_type)
            self._dict_val_types.setdefault(target_expr.name, val_type)
            vfields = self._dict_field_types.setdefault(target_expr.name, {})
            if isinstance(key_expr, LiteralExpr) and isinstance(key_expr.value, str):
                vfields[key_expr.value] = val_type

    def _lookup_dict_val_type(self, target_expr: Expr, slot_idx: int, lit_key: str | None) -> IRType:
        if lit_key is not None:
            if isinstance(target_expr, Identifier) and target_expr.name in self._dict_field_types:
                if lit_key in self._dict_field_types[target_expr.name]:
                    return self._dict_field_types[target_expr.name][lit_key]
            sfields = self._slot_dict_fields.get(slot_idx)
            if sfields and lit_key in sfields:
                return sfields[lit_key]
        if isinstance(target_expr, Identifier) and target_expr.name in self._dict_val_types:
            return self._dict_val_types[target_expr.name]
        return self._slot_dict_val_type.get(slot_idx, IRType.I64)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _emit(self, instr: IRInstr) -> None:
        assert self._cur_blk is not None
        self._cur_blk.instructions.append(instr)

    def _emit_const(self, ir_type: IRType, value: object, *, line: int, col: int) -> IRSlot:
        assert self._cur_fn is not None
        if ir_type == IRType.STR and isinstance(value, str):
            self.ir_module.intern_string(value)
        slot = self._cur_fn.new_slot("__c", ir_type)
        self._emit(IRInstr(op=IROp.CONST, dst=slot.index, extra=value, ir_type=ir_type, line=line, column=col))
        return slot

    def _cast_to_f64(self, slot: IRSlot, line: int, col: int) -> IRSlot:
        if slot.ir_type == IRType.F64:
            return slot
        dst = self._cur_fn.new_slot("__f", IRType.F64)  # type: ignore[union-attr]
        self._emit(IRInstr(op=IROp.CAST_I64_TO_F64, dst=dst.index, args=(slot.index,), ir_type=IRType.F64, line=line, column=col))
        return dst

    def _to_bool(self, slot: IRSlot, line: int, col: int) -> IRSlot:
        if slot.ir_type == IRType.BOOL:
            return slot
        dst = self._cur_fn.new_slot("__b", IRType.BOOL)  # type: ignore[union-attr]
        self._emit(IRInstr(op=IROp.TO_BOOL, dst=dst.index, args=(slot.index,), arg_types=(slot.ir_type,), ir_type=IRType.BOOL, line=line, column=col))
        return dst

    def _unsupported(self, feature: str, line: int, col: int) -> None:
        raise JavNativeCompileError(
            f"Unsupported feature for native compilation: {feature}.",
            filename=self.filename,
            line=line,
            column=col,
            suggestion="Run with '--engine interpreter' or '--engine vm' for full dynamic language features.",
        )


def lower_source_to_ir(source: str, *, filename: str = "<stdin>", module_name: str = "main") -> IRModule:
    """Lex, parse, and lower JAV source into an `IRModule`."""
    source_lines = source.splitlines()
    tokens = Lexer(source, filename=filename).tokenize()
    program = Parser(tokens, filename=filename, source_lines=source_lines).parse()
    return ASTLowerer(module_name=module_name, filename=filename).lower(program)


def lower_module_graph(
    entry_unit: NativeModuleUnit,
    ordered_units: list[NativeModuleUnit],
) -> IRModule:
    """Lower a multi-module dependency graph into a single linked `IRModule`."""
    return ASTLowerer(
        module_name=entry_unit.logical_name,
        filename=str(entry_unit.path),
    ).lower_units(entry_unit, ordered_units)
