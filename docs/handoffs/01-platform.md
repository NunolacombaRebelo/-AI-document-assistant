# Platform maintainer notes

The [development guide](../development.md) documents the supported native and Compose setups.
Keep provider settings in the [environment template](../../.env.example) and backend configuration.
Update the guide when ports, runtime storage or startup commands change.

Keep the Python and React lockfiles reproducible. Run the existing suites with synthetic documents
and mocked model providers. Review the [security policy](../../SECURITY.md) before packaging
any repository snapshot or example data.
