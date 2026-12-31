# Bodrock Web Design maintenance page

Standalone copy of the existing Bodrock holiday maintenance page. It preserves the original logo, artwork, Arial typography, responsive CSS and reduced-motion behavior. The two contact links open an email draft. HTML and CSS handle the entire page, including the artwork animation.

Serve this directory with any static server, for example:

```sh
python3 -m http.server 8000
```

Publish the files through GitHub Pages from the repository root. The page and assets use relative URLs and also work from a project-site subdirectory. GitHub Pages serves the static page as HTTP 200. The page uses a noindex meta tag for the temporary maintenance period.

Keep the production domain and email configuration under the existing approval and rollback process. This repository contains only the public page and its public assets. Production WordPress backups belong in private encrypted storage.
