## MODIFIED Requirements

### Requirement: Server-authoritative query and ordering

Listing SHALL delegate filtering and ordering to the api-finder: the adapter mounts `customSearch` (`apiName` OR `description`, with quote/parenthesys breaking characters stripped from user input), fixes `orderBy=apiId sort=asc`, and the response header `count` represents the FILTERED universe. Window pagination remains an application concern; visibility is decided by the Manager broker, never by the client. A window with negative `--offset` or non-positive `--limit` MUST be rejected before any network call.

#### Scenario: Query is forwarded server-side
- **WHEN** the service is invoked with a query
- **THEN** the port receives the query and the server answers with only matching rows (header `count` counts the matches)

#### Scenario: Invalid window fails fast
- **WHEN** a listing is requested with `--limit 0` or `--offset -1`
- **THEN** the service raises the corresponding `InvalidWindow` error without performing any request
