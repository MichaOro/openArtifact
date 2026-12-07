---
id: security-storage
title: How credentials are stored
summary: Where the values of credentials live, how they are encrypted with the secret key, what is and is not protected, what happens without a key or after the key changed, how to change the key with the old one still readable, and the limits of the protection.
order: 2140
since: 0.1.0
tags: [secret key, encryption, aes, database, rekey, backup, key rotation, hash, token]
---

# How credentials are stored

This page is for the person who runs the instance (the **operator**) and for anyone who wants to know what happens to a value after **Store**.

## Where the values are

Everything is in the SQLite database in the data directory of the instance, in one file with the pipelines and the history. A stored value of an **external** credential sits in the table `secrets`, **encrypted**. Around it, in plain form, the database keeps what is not secret: the name, the type, the description, the optional address (**GitHub server**), the dates and the result of the last test.

An **internal** credential (an access token the application made) is different: the application keeps only a **SHA-256 hash** of the token, never the token. The token is shown once when it is made and cannot be shown again ([Sign-in and access](security-access.md)). Because a token is 256 random bits and no password a person chose, a fast hash is enough.

## How a value is encrypted

- **Cipher:** AES-256 in GCM mode. GCM also detects a changed value.
- **Key:** derived from `OPENARTIFACT_SECRET_KEY` (HKDF with SHA-256). The key that signs the session cookie is derived from the same setting in another way, so the two keys differ.
- **Per value:** a fresh random nonce, and the **name** of the credential is bound to the ciphertext. A value copied to another row (another name) does not decrypt.
- **Where it is decrypted:** only when a node, a tool or a provider needs it, in the process of the application. The value is not written to a log, a result, an event or an answer of the API.

## The secret key

The secret key is a setting of the instance: `OPENARTIFACT_SECRET_KEY`, at least 32 characters, for example the output of `openssl rand -hex 32`. Keep it out of the pipelines and away from the data directory.

| Situation | What happens |
|-----------|--------------|
| An access token is set and the key is the default (`change-me-in-production`) or empty | The application **does not start**: `OPENARTIFACT_SECRET_KEY must be set to a secret of your own when an API token is used (it signs the session cookie)` |
| An access token is set and the key has fewer than 32 characters | The application does not start: `OPENARTIFACT_SECRET_KEY must have at least 32 characters when an API token is used (it signs the session cookie and encrypts stored credentials; for example: python -c "import secrets; print(secrets.token_hex(32))")` |
| A token or key with fewer than 8 different characters | It starts and says so in the log and in the startup notices of the application: make a random one. |
| No access token (open instance) | **Store** is refused: `Set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY first`. Nothing is stored unencrypted. |
| The key was changed and the old one is not listed | A stored value cannot be opened. The node that needs it fails with `Secret NAME cannot be read: the secret key changed`. Other credentials are not affected. |

Changing the secret key (or the access token) also ends every browser session: the sessions are bound to both ([Sign-in and access](security-access.md)).

## Changing the key without losing the values

1. Make a new key. Set it as `OPENARTIFACT_SECRET_KEY` and put the old one in `OPENARTIFACT_SECRET_KEYS_PREVIOUS` (several old keys: comma separated, newest first). Start the application. Values written with an old key stay readable.
2. Stop the application and run `openartifact rekey`. It writes every value again with the current key and says `rewritten with the current key: N, already current: M`. A value that no key opens is named (`NOT readable with any key: NAME`) and left as it is; the exit status is then 1.
3. Remove the old keys from `OPENARTIFACT_SECRET_KEYS_PREVIOUS`.

`rekey` refuses while the application runs (it holds the lock of the data directory) and refuses a key that is not your own (`OPENARTIFACT_SECRET_KEY is not set to a key of your own`).

## Backups

`openartifact backup TARGET` copies the database consistently while the application runs and checks the copy. The credentials stay encrypted in the copy. Keep the secret key with the backup, but **apart** from it: whoever has both can read every value. A backup that is restored makes the tokens of its time active again; revoke on the credentials page what was revoked since.

How to make, check and restore a backup: [Data and backups](operation-backup.md).

## What this protects, and what it does not

- It protects against someone who gets only the database file or a backup, against a screenshot of a page, and against a log: no value is in them.
- Whoever has the secret key **and** the database can read every value. So can whoever can sign in to the instance and run a node that may read the secret and send it somewhere ([Secrets in references](security-secret-references.md) explains the masking and its limit).
- While a node runs, the application holds the decrypted value in memory. The code of an Execute Command node in the sandbox reaches neither the database nor the key ([Protection while running](security-running.md)); with the unsandboxed runtime of a development setup it does not have that boundary.
- A password inside a **PostgreSQL connection** URL or a token a service gives back is only as safe as the place it is sent to. The [guard of outgoing requests](integration-nodes-outgoing-guard.md) decides which addresses a node may call.

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `Set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY first` | The instance is open or has the default key. | Set both and restart. |
| `Secret NAME cannot be read: the secret key changed` | The key is not the one the value was stored with. | Put the old key into `OPENARTIFACT_SECRET_KEYS_PREVIOUS`, or store the value again. |
| `NOT readable with any key: NAME` | `rekey` found a value no listed key opens. | Add the key it was stored with, or store the value again on the credentials page. |
| Every browser is signed out after a restart | The token or the key changed. | Sign in again. |

## Limits

- There is one secret key for all values. A different key per credential does not exist.
- The database is not encrypted as a whole; only the credential values are.
- The key is read from the settings of the instance (the environment or the `.env` file).

## Related pages

[The credentials page](security-credentials.md), [Protection while running](security-running.md).
