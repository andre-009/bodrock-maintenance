# GlobalHosting247 release workflow

The deployment workflow tests pull requests and publishes from `main` after validation. It operates only on the static maintenance repository. The existing GitHub Pages workflow remains separate.

## Connect the hosting account once

1. Confirm that the account has SSH shell access, Python 3.8 or newer, and that the `.com` cPanel document root is the real `$HOME/bodrock-maintenance` directory. Verify the production page and origin certificate before commissioning. cPanel may expose SSH Access, Terminal, Git Version Control and SFTP separately. At the time this workflow was prepared, the authenticated cPanel session was unavailable for inspection. If shell access is disabled and only SFTP is available, commissioning requires a separate directory-scoped SFTP transport. This workflow requires an SSH shell for locking and rollback.
2. Put the reviewed `ops/cpanel_deploy.py` and `ops/maintenance_release.py` outside the web root in the hosting account's `$HOME/.local/lib/bodrock-deploy`. The forced command finds the hosting user's actual home directory and accepts no destination path from the runner. Preserve the existing document root's redirects and the original WordPress directory. The hosting runtime must be able to reach both public HTTPS URLs for server-side verification.
3. Generate a dedicated Ed25519 key. Authorize only its public key in the account's `authorized_keys`, using the hosting account's verified absolute paths. Example entry (substitute the actual executable path, script path and public key):

   ```text
   restrict,command="/usr/bin/python3 /home/HOSTING_USER/.local/lib/bodrock-deploy/cpanel_deploy.py" ssh-ed25519 PUBLIC_KEY bodrock-maintenance
   ```

   The dedicated key may run the fixed deploy and rollback commands only. The script targets the five approved static files and retains a private rollback snapshot under the maintenance directory. Confirm the key cannot obtain a shell or forward ports. Verify the server's SSH fingerprint against the hosting provider's trusted record before recording the matching `known_hosts` line.

4. Under repository settings, create a `cpanel-production` environment restricted to `main`. Set its variables `CPANEL_SSH_HOST`, `CPANEL_SSH_PORT` and `CPANEL_SSH_USER`. Store `CPANEL_SSH_PRIVATE_KEY` and `CPANEL_SSH_KNOWN_HOSTS` as environment secrets. Keep the private key out of chat, the repository and logs. If GitHub permits branch protection, require a pull request and the **Validate maintenance release** status check on `main`, and block force pushes. The approved merge is the production release decision.

## Controlled first release

Keep the repository variable `BODROCK_CPANEL_DEPLOY_ENABLED` unset until commissioning. After the workflow has been reviewed and merged, verify the host fingerprint and restricted key, set the repository variable to `true`, then manually dispatch **Maintenance release** on `main` using the current unchanged site content. Confirm the **Publish to GlobalHosting247** job ran and that both public names display the correct page. Later main pushes run automatically. The production job uses a shared queue and a second lock on the hosting server.

HTTPS checks compare the exact HTML, stylesheet and image bytes on `www` and confirm that the apex lands on the expected HTTPS page. Failed host checks restore the previous files. A failed independent Actions check requests rollback for the same deployment attempt. GitHub and server logs show the result. For an older approved release, revert the relevant commit through a new pull request. Leave the GitHub Pages custom-domain settings, DNS and mail settings in place.

The static build currently includes only `index.html`, `styles.css` and the three approved PNG assets. To introduce new public files, update and review the shared allowlist and reinstall that reviewed server helper before its first production use. If a credential is lost, revoke the dedicated public key entry and rotate the GitHub secret.

Local verification:

```sh
python3 -m unittest discover -s tests -v
python3 ops/maintenance_release.py . /tmp/bodrock-maintenance.zip
```
