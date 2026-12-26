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


@dataclass
class _FnSig:
    name: str
    ir_name: str
    params: list[str]
    param_types: list[IRType]
    return_type: IRType
    stmt: FunctionStmt
    filename: str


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
        self._list_elem_types: dict[str, IRType] = {}  # var_name -> element type
        self._dict_key_types: dict[str, IRType] = {}   # var_name -> key type
        self._dict_val_types: dict[str, IRType] = {}   # var_name -> fallback val type
        self._dict_field_types: dict[str, dict[str, IRType]] = {}  # var_name -> {str_key: val_type}
        self._slot_dict_fields: dict[int, dict[str, IRType]] = {}
        self._slot_dict_child_fields: dict[int, dict[str, dict[str, IRType]]] = {}
        self._slot_dict_val_type: dict[int, IRType] = {}
        self._slot_dict_key_type: dict[int, IRType] = {}
        self._slot_list_elem_type: dict[int, IRType] = {}
        self._cur_fn: IRFunction | None = None
        self._cur_blk: BasicBlock | None = None
        self._vars: dict[str, IRSlot] = {}
        self._loops: list[_LoopTargets] = []

    def lower(self, program: Program) -> IRModule:
        """Lower a single-file Program AST into an `IRModule`."""
        unit = NativeModuleUnit(
            alias=self.module_name,
            logical_name=self.module_name,
            path=None,  # type: ignore[arg-type]
            program=program,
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
                    if stmt.is_async:
                        self.filename = str(unit.path) if unit.path else self.filename
                        self._unsupported("async functions", stmt.line, stmt.column)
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
            for fn_stmt, ir_name in unit_fn_stmts[uid]:
                sig = self._fn_sigs[ir_name]
                if fn_stmt.return_type is None:
                    sig.return_type = self._infer_return_type(fn_stmt, sig)

        # Pass 2: lower dependency functions and optional dependency init functions
        init_fn_names: list[str] = []
        for unit in ordered_units:
            if unit is entry_unit:
                continue
            uid = id(unit)
            self.filename = str(unit.path) if unit.path else self.filename
            self._local_fn_map = unit_local_fns[uid]
            self._module_exports = unit_imports[uid]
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
                exp = self._module_exports.get(e.callee.target.name)
                if exp and e.callee.name in exp:
                    target_ir = exp[e.callee.name]
                    if target_ir in self._fn_sigs:
                        return self._fn_sigs[target_ir].return_type
            return self._quick_expr_type(e)

        found: set[IRType] = set()

        def _scan(body: list[Statement]) -> None:
            for s in body:
                if isinstance(s, SetStmt) and isinstance(s.target, Identifier):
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
            if sig.return_type == IRType.F64:
                ret_slot = self._emit_const(IRType.F64, 0.0, line=fn_stmt.line, col=fn_stmt.column)
            elif sig.return_type == IRType.STR:
                ret_slot = self._emit_const(IRType.STR, "", line=fn_stmt.line, col=fn_stmt.column)
            elif sig.return_type == IRType.BOOL:
                ret_slot = self._emit_const(IRType.BOOL, False, line=fn_stmt.line, col=fn_stmt.column)
            else:
                ret_slot = self._emit_const(IRType.NONE, None, line=fn_stmt.line, col=fn_stmt.column)
            self._emit(IRInstr(op=IROp.RET, args=(ret_slot.index,), ir_type=sig.return_type, line=fn_stmt.line, column=fn_stmt.column))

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
            val_slot = self._lower_expr(stmt.value)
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
                existing = self._vars.get(name)
                if existing is not None and existing.ir_type == val_slot.ir_type:
                    self._emit(IRInstr(op=IROp.COPY, dst=existing.index, args=(val_slot.index,), ir_type=existing.ir_type, line=line, column=col))
                    target_slot = existing
                else:
                    slot = self._cur_fn.new_slot(name, val_slot.ir_type)  # type: ignore[union-attr]
                    self._emit(IRInstr(op=IROp.COPY, dst=slot.index, args=(val_slot.index,), ir_type=slot.ir_type, line=line, column=col))
                    self._vars[name] = slot
                    target_slot = slot
                if isinstance(stmt.value, ListExpr) and stmt.value.elements:
                    et = self._quick_expr_type(stmt.value.elements[0])
                    if et is not None:
                        self._list_elem_types[name] = et
                        self._slot_list_elem_type[target_slot.index] = et
                elif val_slot.index in self._slot_list_elem_type:
                    self._list_elem_types[name] = self._slot_list_elem_type[val_slot.index]
                    self._slot_list_elem_type[target_slot.index] = self._slot_list_elem_type[val_slot.index]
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
            self._emit(IRInstr(op=IROp.PANIC, args=(msg.index,), extra=self.filename, line=line, column=col))
            return

        if isinstance(stmt, ExprStmt):
            if isinstance(stmt.expression, Identifier):
                target_ir = self._local_fn_map.get(stmt.expression.name)
                if target_ir and target_ir in self._fn_sigs:
                    sig = self._fn_sigs[target_ir]
                    if len(sig.params) == 0:
                        dst = self._cur_fn.new_slot("__call_tmp", sig.return_type)  # type: ignore[union-attr]
                        self._emit(IRInstr(op=IROp.CALL, dst=dst.index, extra=sig.ir_name, ir_type=sig.return_type, line=line, column=col))
                        return
            self._lower_expr(stmt.expression)
            return

        if isinstance(stmt, FunctionStmt):
            self._unsupported("nested functions / closures", line, col)
        if isinstance(stmt, ImportStmt):
            self._unsupported(f"import '{stmt.target}'", line, col)
        if isinstance(stmt, TryStmt):
            self._unsupported("try/catch exception blocks", line, col)
        if isinstance(stmt, ExpectStmt):
            self._unsupported("expect assertions", line, col)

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
            slot = self._vars.get(expr.name)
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
            self._unsupported("await expressions", line, col)

        if isinstance(expr, MemberExpr):
            container = self._lower_expr(expr.target)
            if container.ir_type != IRType.DICT:
                self._unsupported(f"member access '.{expr.name}' on {container.ir_type.value}", line, col)
            key_slot = self._emit_const(IRType.STR, expr.name, line=line, col=col)
            val_t = self._lookup_dict_val_type(expr.target, container.index, expr.name)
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
                return dst
            if left.ir_type.is_numeric and right.ir_type.is_numeric:
                lf = self._cast_to_f64(left, line, col)
                rf = self._cast_to_f64(right, line, col)
                op_map_f = {"-": IROp.SUB_F64, "*": IROp.MUL_F64, "%": IROp.MOD_F64, "**": IROp.POW_F64}
                dst = self._cur_fn.new_slot("__farith", IRType.F64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=op_map_f[op], dst=dst.index, args=(lf.index, rf.index), extra=self.filename, ir_type=IRType.F64, line=line, column=col))
                return dst
            raise JavNativeCompileError(f"Operator '{op}' expects numbers, got {left.ir_type.value} and {right.ir_type.value}.", filename=self.filename, line=line, column=col)

        if op == "/":
            if left.ir_type == IRType.I64 and right.ir_type == IRType.I64:
                dst = self._cur_fn.new_slot("__div", IRType.F64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.DIV_I64, dst=dst.index, args=(left.index, right.index), extra=self.filename, ir_type=IRType.F64, line=line, column=col))
                return dst
            if left.ir_type.is_numeric and right.ir_type.is_numeric:
                lf = self._cast_to_f64(left, line, col)
                rf = self._cast_to_f64(right, line, col)
                dst = self._cur_fn.new_slot("__fdiv", IRType.F64)  # type: ignore[union-attr]
                self._emit(IRInstr(op=IROp.DIV_F64, dst=dst.index, args=(lf.index, rf.index), extra=self.filename, ir_type=IRType.F64, line=line, column=col))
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

        # Module-qualified function call: `alias.fn(args...)`
        if isinstance(expr.callee, MemberExpr) and isinstance(expr.callee.target, Identifier):
            alias = expr.callee.target.name
            fn_name = expr.callee.name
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

        target_ir = self._local_fn_map.get(name)
        sig = self._fn_sigs.get(target_ir) if target_ir else None
        if sig is None:
            self._unsupported(f"built-in or unknown function '{name}'", line, col)

        return self._emit_sig_call(sig, args, name, line, col)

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
