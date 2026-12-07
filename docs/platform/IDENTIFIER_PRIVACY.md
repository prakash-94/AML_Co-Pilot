# Identifiers: tokens, domains and who may read what

Written 2026-12-06 (Stage 6C-2, step 3; D-148). It describes how national identity numbers and company registration numbers, on customers, on companies and on the made-up sanctions-style list, travel through Bronze and Silver. All data is made up. This describes the local stand-in; nothing here has been provisioned in Databricks.

## In plain words

A raw identifier (for example a national identity number) is kept only where the raw input is kept: the input files and Bronze, which are restricted. On the way into Silver every identifier is replaced by a **token**: a keyed fingerprint (HMAC-SHA256 with a secret key that is not in the code). The same identifier always gives the same token, so rows can still be matched, but without the key nobody can get the identifier back. Silver, Gold and detection only ever see tokens.

## Token domains

A token is made from the identifier **and a domain name**, so the same text in two different roles never matches by accident.

| Where the identifier is | Raw column (Bronze) | Token column (Silver) | Domain |
|---|---|---|---|
| A customer's national identity number | `national_id` | `silver_restricted.customer_pii.national_id_token` | `national_id` |
| A company's registration number (DM2) | `registration_identifier` | `silver.business.registration_id_token` | `registration_identifier` |
| A list entry whose identifier type is `NATIONAL_ID` (DM2) | `identifier_value` | `silver.watchlist_entry.identifier_token` | `national_id` |
| A list entry whose identifier type is `COMPANY_REGISTRATION` (DM2) | `identifier_value` | `silver.watchlist_entry.identifier_token` | `registration_identifier` |

- **Equal identifiers of the same type match.** A national number on the list gets exactly the token of the same number on a customer, and a registration number on the list exactly the token of the same number on a company. This is what the blocking policy (SBP-1, `SANCTIONS_BLOCKING_POLICY.md`) joins on.
- **Different types never share a domain.** The same text as a national number and as a registration number gives two different tokens.
- **An unknown or missing type gives no token.** The row is not stored in Silver: it goes to the quarantine (rule `TOKEN_DOMAIN:identifier_token`, or the table's own CHECK rules), so an identifier is never silently dropped or protected in the wrong domain.
- Names are not identifiers and are not tokenised this way. A name can never block a payment (D-143).

## Who may read what

| Place | What it holds | Who may read it |
|---|---|---|
| The input files and Bronze (`bronze` schema, `landing`) | The raw identifiers, as sent | Restricted. The loader and the Bronze and Silver checks read them. A new account gets nothing from here without the owner's approval and a test (D-120) |
| `silver` (open tables) | Tokens only. `watchlist_entry` holds `identifier_token`; `business` holds `registration_id_token`; the raw identifier column does not exist | Silver readers |
| `silver_restricted` | Names, addresses and customer tokens. Also the **quarantine**, which keeps the raw row of anything Silver could not trust, so it can hold a raw identifier of a rejected row | Restricted. The quarantine is never read by Gold or detection |
| Gold | Reads a fixed list of Silver tables; the raw column names and the new token columns appear nowhere in its code (a test checks this) | Gold readers |
| Detection | `detection/screening.py` reads tokens to find authoritative matches; it never reads a raw identifier | Detection |
| Logs, run records, check results and reports | Counts, rule names and ids only. A test searches every monitoring and audit table and every returned result for the raw identifiers and finds none | Anyone with those records |

## Limits

- The raw identifiers are made-up values in made-up files; the protection described is a design and a test, not a statement about real data.
- The quarantine keeps raw rows on purpose (for repair), inside the restricted schema.
- The secret key lives in the Databricks secret `aml_platform` / `token_key` (never printed or replaced: replacing it would change every token). The tests use a made-up key.
- DM2's tables and columns exist in the local stand-in only. No Databricks table, volume, job or migration has been created for them.
