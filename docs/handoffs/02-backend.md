# Backend maintainer notes

Use the [API contract](../contracts/api.md) for request and response shapes and the
[retrieval contract](../contracts/retrieval.md) for indexing and retrieval behavior. The
[backend reference](../backend.md) explains configuration, error handling and storage.

Preserve a keyless lexical path. Check document indexing, provider failures and citation
validation with synthetic fixtures and mocked providers when changing those areas.
