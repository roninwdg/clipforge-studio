# Contributing to ClipForge Studio

Contributions, bug reports, and feature ideas are welcome!

## Getting Started

1. Fork the repository and clone your fork:
   ```powershell
   git clone https://github.com/<your-username>/clipforge-studio.git
   cd clipforge-studio
   ```
2. Install Python dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` if you want to configure optional API keys locally (never commit `.env` or `data/*.db`).
4. Run the automated test suite before opening a pull request:
   ```powershell
   python tests\run_tests.py
   ```

## Pull Request Guidelines

- Keep changes focused and well-tested.
- Do not commit binaries (`bin/*.exe`), local databases (`data/*.db`), media outputs, or credentials.
- Describe the motivation and how you verified the change in your PR description.
