# Legacy trace-routes-viewer

This directory contains the legacy TRACER React viewer retained for historical
reference and for the committed static bundle still referenced by the legacy
Django template.

The npm/react-scripts build toolchain is retired and unsupported. In particular,
the old `package.json` and `package-lock.json` were removed because they pulled
a vulnerable development-only `webpack-dev-middleware` through
`react-scripts` / `webpack-dev-server`.

The committed files under `build/` remain the legacy runtime artifact. Current
TRACER v2 development and production deployment use `frontend-v2/`, which has
its own maintained dependency manifest and build pipeline.

Do not recreate or use the retired legacy npm development server. If the legacy
viewer ever needs to be rebuilt, migrate the source to a maintained toolchain
instead of restoring the old Create React App dependency tree.
