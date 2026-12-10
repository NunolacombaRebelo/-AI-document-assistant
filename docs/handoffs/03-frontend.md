# Frontend maintainer notes

[Aurora React](../../aurora-react/README.md) is the primary workspace. Its
[roadmap](../../aurora-react/docs/frontend-roadmap.md) tracks design changes, technical follow-ups
and planned capabilities. Streamlit remains available as a [legacy interface](../frontend.md).

Both clients use the [HTTP API contract](../contracts/api.md). Run mocked React tests and the
existing Streamlit suite when a shared API change affects both clients. Provider keys belong
on the server.
