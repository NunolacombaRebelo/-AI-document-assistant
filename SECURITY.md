# Security policy

## Reporting a vulnerability

**Maintainer action.** Keep the source code local until private vulnerability reporting is enabled
and verified. On the empty public GitHub repository, open **Settings**, then
**Advanced Security** under **Security and quality**. Enable **Private vulnerability
reporting** and verify that **Report a vulnerability** appears on the repository's
Advisories page. This setting is pending. See the [GitHub configuration guide](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository).

Once the repository's **Report a vulnerability** option is available, use it for private
reports. Include the affected commit or version, expected and observed behavior, impact, and
reproduction steps using synthetic inputs. Keep credentials, actual documents and unpublished
details out of the report. If the private reporting option is unavailable, retain the details
privately until the maintainer provides an approved channel.

Give the maintainer time to investigate and coordinate a fix before sharing technical details
publicly. Share only the minimum evidence required to reproduce the issue.

## Credentials and deployment

- Put provider keys in the backend environment or the ignored root `.env`. Use the
  [blank environment template](.env.example) for shared examples. Keep credentials out of
  Git, logs, screenshots, issue reports and all `VITE_` variables.
- Revoke or rotate any credential exposed in a commit, log or release archive. Assess
  exposure separately from removing the file from the current tree.
- The supplied setup targets local development with loopback host bindings. Add suitable
  authentication, authorization and network controls before making the API available to others.

## Uploaded and indexed data

- Use synthetic, public or otherwise authorized PDFs. Treat extracted text, filenames,
  embeddings, indexes and backups as sensitive when the source document is sensitive.
- Native runs store data under `.data/` by default. Compose persists it in the named
  `vector-data` volume. Restrict access to both and apply your retention policy to
  uploads and derived data.
- Configured providers can receive questions, passages or document text. Check the
  provider's data-handling terms and use endpoints approved for the material. The default
  lexical workflow can process and search documents without model credentials.
