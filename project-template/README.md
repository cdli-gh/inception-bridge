# INCEpTION project templates (layer schema v1)

`sumerian---default.json` and `akkadian---default.json` are the
`exportedproject.json` of the two pilot projects as exported by
INCEpTION after the schema v1 layer configuration was applied
(2026-08-24): the `webanno.custom.CDLIWord` span layer (single token,
no stacking; features cdliId, cf, gw, misc, segm, sense, xpos) and the
built-in Dependency layer with `cross_sentence` enabled. They carry
project permissions but no documents.

TSV headers hard-bind fully qualified type names, so every routed
project must match this configuration exactly (docs/LAYERS.md). To
(re)create a project from a template instead of clicking in the UI:

```sh
zip project.zip exportedproject.json   # from the template JSON
curl -u "$AERO_USER:$AERO_PASSWORD" -F "file=@project.zip" \
  "$INCEPTION_URL/api/aero/v1/projects/import"
```

The importing account needs ROLE_ADMIN in addition to ROLE_REMOTE
(grant temporarily; the bridge service account does not keep it). The
project name in the JSON determines the slug (`Sumerian - default`
becomes `sumerian---default`); `project_name` fields inside layers and
features must match the project name.

When the layer configuration changes: apply it, re-export the
projects, and replace these files in the same change.
