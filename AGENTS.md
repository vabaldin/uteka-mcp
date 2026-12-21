# Instructions for AI agents

## Tests

- Cover every significant piece of code with unit tests.
- Design and maintain an end-to-end functional test.
- Use GitHub Actions for CI/CD.

## Security

LLM-related security concerns:

- LLM must never read contact information, passwords, bank card data, access tokens, etc.
- LLM agent should be given with only tools it needs for getting its task to be done.
- Any serious irreversible action such as an order or payment must be approved by the user, the agent must not have the tools for doing this actions.

## Documentation

- Never write a README.

## Pull requests

- Always deliver changes via pull requests with `gh`.
- For every PR spawn review subagent that exhaustively reviews every PR on every new commit until findings completey disappear.
- Write any findings as comments with GitHub plugin.
- Use short, informative description for every PR.

