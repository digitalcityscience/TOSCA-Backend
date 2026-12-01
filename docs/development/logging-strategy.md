# Logging

How the TOSCA backend configures logging and how code writes to it. The file name stays `logging-strategy.md`.

## Configuration

The `LOGGING` setting in `tosca_api/settings/base.py` defines the base configuration. Development and production settings change it.

| Logger | Records | Base handlers |
|---|---|---|
| `tosca_api` | All application code, level `INFO` | console, rotating file `logs/tosca_api.log` |
| `tosca_api.apps.authentication` | Token and login handling, level `INFO`, does not propagate to `tosca_api` | security console and rotating file `logs/security.log` |
| `django.security` | Django security events, level `INFO` | same as authentication |
| `django.request` | Request errors, level `ERROR` | file |
| root | Everything else, level `WARNING` | console |

The two files rotate at 10 MB and keep five backups, and are written as JSON by `python-json-logger`. The security handlers pass only `WARNING` and above.

| Environment | Settings module | Behavior |
|---|---|---|
| Development | `settings/development.py` | Console only, level `DEBUG` for `tosca_api` and authentication, verbose format with process and thread. The file handlers are removed. |
| Production | `settings/production.py` | No log files. JSON on standard output for `tosca_api` and on standard error for authentication, `django.security` and `django.request`, so the container runtime collects the logs. The error stream passes `WARNING` and above. |
| Tests | `settings/test.py` | The base configuration. |

There is no environment variable for the log level. To change a level, change the `LOGGING` setting.

## Use in code

Every module that logs creates its own logger:

```python
import logging

logger = logging.getLogger(__name__)
```

Add context as structured fields with `extra`. Authentication, role sync and organization provisioning do this, for example:

```python
logger.warning("Keycloak token without preferred_username", extra={"sub": sub})
```

## Rules

- Application code does not call `print()`. It uses a logger.
- Code under `tosca_api/apps/authentication/` logs login, account-linking and role events through its module logger, which routes to the security handlers. Loggers outside that package, such as `core/jwt_utils.py`, go to the `tosca_api` handlers.
- Never log passwords, password hashes, raw tokens, secrets or raw request bodies.
- Use the levels this way: `DEBUG` for diagnosis in development only, `INFO` for normal operations, `WARNING` for unexpected events that the system survives, `ERROR` for a failed operation, `CRITICAL` for a failure that stops the process.

## Related

- [Setup and configuration](../guides/setup-and-configuration.md)
- [Backend image and start-up](../guides/deployment.md)
- [Authentication, authorization and organizations](../architecture/auth-and-organizations.md)
