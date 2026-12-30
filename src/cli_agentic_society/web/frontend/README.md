# CAS Web UI frontend

Single-page UI served by `cas web`.

## Stack

React 19, TypeScript, Vite, Tailwind CSS, Zustand, lucide-react. Tests use Vitest and React
Testing Library. The backend is FastAPI (`../app.py`).

## Development

Start the backend, then the Vite dev server (it proxies API calls to the backend):

```bash
cas web --no-open          # prints the URL and token, default port 8765
npm install
npm run dev
```

## Production

`cas web` serves the built files from `../static/`. That folder is committed to Git because
`uv tool install git+https://...` builds the wheel without Node. Rebuild and commit it after any
frontend change:

```bash
npm run build              # writes to ../static
npm test                   # Vitest
```

`node_modules/` is ignored by Git.
