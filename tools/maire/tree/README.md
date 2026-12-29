# `tree/`

Renderer-independent installer wizard data and behavior.

- `expr.py` defines the portable condition language used by visibility,
  enabled-state and transitions.
- `field.py` defines the shared widget vocabulary.
- `page.py` defines ordered pages and transitions.
- `wizard.py` validates, traverses and validates a wizard.
- `tool_wizard.py`, `plugin_wizard.py` and `uninstall_wizard.py` build the
  three supported flows.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`__init__.py`](__init__.py) — Declarative, renderer-independent installer wizard trees.
- [`expr.py`](expr.py) — Portable expressions for wizard visibility and transitions.
- [`field.py`](field.py) — Fields in the portable installer wizard vocabulary.
- [`page.py`](page.py) — Pages and transitions in a declarative installer wizard.
- [`plugin_wizard.py`](plugin_wizard.py) — Wizard tree for installing an editor extension.
- [`tool_wizard.py`](tool_wizard.py) — Wizard tree for installing a command-line tool.
- [`uninstall_wizard.py`](uninstall_wizard.py) — Wizard tree for safely uninstalling an installed project.
- [`wizard.py`](wizard.py) — Validation and traversal of declarative installer wizards.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
