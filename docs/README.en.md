# Qircuit Studio

A Windows desktop quantum-circuit editor and simulator, similar to IBM Quantum Composer but more complete and highly customizable (dockable workspaces, themes, style snippets, plugins). All simulation is done by Qiskit and Aer; this project only adds conversion, analysis wrappers and the UI.

The UI is available in Traditional Chinese and English (switch in Settings). Long-form documentation is currently in Traditional Chinese: see [docs/使用說明.md](使用說明.md).

## Features

- **Circuit editing**: drag-and-drop gates (single/multi-qubit, parameterized, custom), measure/reset/barrier/`if_test`, registers, undo/redo, project files (`.qcs`).
- **Import / export**: OpenQASM 2/3, LaTeX, images, CSV; Qiskit code view; template library.
- **Simulation & visualization**: histograms, statevector, Bloch sphere, Q-sphere, quantum-information metrics, step-by-step inspector, parameter sweeps.
- **Noise & experiments**: eight noise channels, fake backends, readout-error mitigation, comparison mode, transpile view.
- **IBM Quantum** (plugin): the API token is stored only in the Windows Credential Manager (keyring); never in files or logs.
- **Customization**: command palette (`Ctrl+P`), keybindings, workspaces, themes, style snippets, plugins.

## Run from source (Python 3.12)

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
.venv\Scripts\python.exe main.py
```

Run the tests with `.venv\Scripts\python.exe -m pytest -m "not slow"`.

## License

[MIT](../LICENSE). Third-party packages keep their own licenses: see [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
