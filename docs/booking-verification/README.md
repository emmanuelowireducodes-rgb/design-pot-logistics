# Verified booking to delivery

This check starts the real Django server on loopback against a fresh, disposable SQLite database. Three independent signed-in sessions (customer, dispatch, and rider) follow the **same** delivery using the actual forms, CSRF checks, service functions, and database. No production records, external services, or payment transfers are used.

| Exercise | Verified result |
| --- | --- |
| Invalid phone, followed by corrected details | No delivery or quote on the failed form. A correction creates exactly one delivery with one fixed-price quote. |
| Repeat the same booking | The app returns the same quote; it does not create another row. |
| Customer confirms, dispatcher views the assignment, rider opens the job | All three roles see the same delivery reference. |
| Rider departs, picks up the parcel, and records transit | Status advances. Repeating departure creates no second status event. |
| Rider omits recipient, corrects it, and completes delivery | The invalid submission leaves the job in transit and does not record proof. The corrected form saves delivery proof visible to all three roles. |

Three existing checks also passed for recorded cash-on-delivery bookkeeping, duplicate bookings, and resuming an unreachable delivery. Results apply to source commit [5e9307e](https://github.com/emmanuelowireducodes-rgb/design-pot-logistics/commit/5e9307e421ad3841d34bbc6b50bccafdb6300b28).

## Reproduce

Install the project dependencies into its local virtual environment as documented in the repository. From this directory:

```sh
bash verify.sh ../..
```

Set `PYTHON_BIN` if the checkout uses a virtual environment other than `.venv/bin/python`. The runner does not load application environment credentials and discards the temporary database.

**Not verified here:** PostgreSQL concurrent writes, production hosting, live maps, Google sign-in, push notifications, and external payment providers. This tests sequential retry handling, not locking under concurrency.
