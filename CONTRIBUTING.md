# Contributing

Use [GitHub Issues](https://github.com/abutheboss/open-invoice-toolkit/issues) to report a bug or propose a change. Include the Python version, operating system, command, expected behavior, and what happened. Use fictional invoice data in examples and attachments.

1. Fork the repository, clone your fork, and create a branch for your change.
2. Set up a virtual environment using the [README](README.md#install), then install the toolkit and test dependencies.

   ```sh
   python -m pip install -e ".[test]"
   ```

3. Add or update tests for the behavior you change. Update the README if usage changes.
4. Run `python -m unittest discover -s tests -v` from the repository root.
5. Open a pull request describing the change and how you verified it.
