# JAV Language Extension (Custom Icon & Syntax Highlighting)

Replaces the default Java icon and adds JAV syntax highlighting for `.jav` and `.jbc` files in VS Code and Antigravity IDE.

## Quick Local Install

Symlink this folder into your editor's extensions directory, then reload the window:

```bash
# For VS Code
ln -s "$(pwd)/editors/vscode-jav" ~/.vscode/extensions/jav-lang.jav-language-0.5.0

# For Antigravity IDE (if using ~/.antigravity/extensions)
mkdir -p ~/.antigravity/extensions
ln -s "$(pwd)/editors/vscode-jav" ~/.antigravity/extensions/jav-lang.jav-language-0.5.0
```

Then in your editor:
1. Run **Developer: Reload Window**.
2. Open **File Icon Theme** and choose **JAV File Icons** (or keep your current theme — `.jav` files now use the `jav` language ID with syntax highlighting and custom icon metadata instead of Java!).
