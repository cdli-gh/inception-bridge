# INCEpTION project templates (layer schema v1)

`sumerian---default.json` and `akkadian---default.json` are the
`exportedproject.json` of the two pilot projects as exported by
INCEpTION after the schema v1 layer configuration was applied
(2026-08-24): the `webanno.custom.CDLIWord` span layer (single token,
no stacking; features cdliId, cf, gw, misc, segm, sense, xpos) and the
built-in Dependency layer with `cross_sentence` enabled. They carry
no documents and no account names: who manages a project is said
where the project is made, in the environment.

TSV headers hard-bind fully qualified type names, so every routed
project must match this configuration exactly (docs/LAYERS.md). To
(re)create a project from a template instead of clicking in the UI:

```sh
export INCEPTION_PROJECT_MANAGERS="first-account,second-account"
python3 -m inception_bridge project-archive \
  project-template/sumerian---default.json -o project.zip
curl -u "$AERO_USER:$AERO_PASSWORD" -F "file=@project.zip" \
  "$INCEPTION_URL/api/aero/v1/projects/import"
```

`project-archive` writes the archive INCEpTION imports and gives each
account named in `INCEPTION_PROJECT_MANAGERS` the three project roles
(manager, curator, annotator). With the variable unset the archive
names nobody; an INCEpTION administrator still reaches the project.
The service account of the bridge belongs in that list.

The importing account needs ROLE_ADMIN in addition to ROLE_REMOTE
(grant temporarily; the bridge service account does not keep it). The
project name in the JSON determines the slug (`Sumerian - default`
becomes `sumerian---default`); `project_name` fields inside layers and
features must match the project name.

When the layer configuration changes: apply it, re-export the
projects, empty `project_permissions` in the exported file, and
replace these files in the same change.
