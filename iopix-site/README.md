# iopix.net

iopix.net sends every visitor on to ioPix's pages on iosuite.iothing.net: the home page to the ioPix page, `/privacy/`
(the privacy link of the App Store listing) to the privacy policy of the Apple apps, and the documentation addresses
to the nearest page of the ioSuite guide. All of it is [`site/_redirects`](site/_redirects); `site/index.html` is only
there in case a browser gets past the rules.

It is the Cloudflare Pages project `iopix`. The workflow `.github/workflows/iopix-site.yml` sends `site/` to it with
Wrangler when this folder changes on main, using the repository secrets `CLOUDFLARE_API_TOKEN` and
`CLOUDFLARE_ACCOUNT_ID` (see [docs/CLOUDFLARE.md](../docs/CLOUDFLARE.md)); the token needs **Account › Cloudflare
Pages › Edit** as well.
