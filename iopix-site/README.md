# iopix.net

The ioPix website: the landing page and the privacy policy (`landing/`, plain HTML) and the documentation (`docs/`,
MkDocs Material), served from the Cloudflare Pages project `iopix` at https://iopix.net. The App Store listing of the
iPhone and iPad app links to its privacy policy, https://iopix.net/privacy/.

```sh
pip install -r ../docs/requirements.txt
sh build.sh            # builds site/: landing page at /, documentation at /docs/
```

`build.sh` copies ioPix's screenshots (`iopix/docs/screenshots`) and the App Store badge in, writes the
configuration reference from `iopix/app.json` (`tools/configuration.py`), builds the documentation, then writes
`_redirects` for addresses that moved and `sitemap.xml`, and stops on any link inside the site that leads to nothing
(`tools/finish.py`).

The workflow `.github/workflows/iopix-site.yml` builds it on every pull request that touches it, and on main sends
`site/` to Cloudflare Pages with Wrangler. It uses the repository secrets `CLOUDFLARE_API_TOKEN` and
`CLOUDFLARE_ACCOUNT_ID` (see [docs/CLOUDFLARE.md](../docs/CLOUDFLARE.md)); the token needs **Account › Cloudflare
Pages › Edit** as well.
