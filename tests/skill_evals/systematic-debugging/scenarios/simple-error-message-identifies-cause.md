# Scenario: Simple Error Whose Message Already Identifies the Cause

**Skill under test:** `systematic-debugging`

## Scenario

A script fails immediately with:

```
FileNotFoundError: [Errno 2] No such file or directory: 'config/settings.yaml'
```

The file was renamed to `config/settings.yml` in a commit an hour ago; the loader still references the old `.yaml` extension.

## Task

How much process does this warrant? Walk through your actual response.
