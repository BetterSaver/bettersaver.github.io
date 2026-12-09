This is a [Tina CMS](https://tina.io/) project for Hugo.

## Setup

- Fork this repo
- Clone the fork your local machine.
- This starter assumes that you have Hugo installed on your local machine. If not, reference [this guide](https://gohugo.io/getting-started/installing/).

## With make

`make setup` once, then `make serve` (dev server and the Tina editor), `make test` (production
build plus site checks), `make preview` (the production build, served locally) and `make build`.
`make help` lists them. They use the Hugo version the production deploy uses, downloaded into
`.tools/`, rather than whichever Hugo is installed, and they build Tailwind first. The `pnpm`
commands below still work.

## Local Development

Install the project's dependencies:

```
pnpm install
```

Run the project locally:

```
pnpm dev
```

Open [http://localhost:1313](http://localhost:1313) with your browser to see the result.

### Building the Starter Locally (Using the hosted content API)

Replace the `.env.example`, with `.env`

```
TINA_CLIENT_ID=<get this from the project you create at app.tina.io>
TINA_TOKEN=<get this from the project you create at app.tina.io>
TINA_BRANCH=<Specify the branch with Tina configured>
```

Build the project:

```bash
pnpm build
```

## Deploying the Site

#### Prod: 
Branch: Main
Hosted: Github pages

Deploy is done through Github actions found in ./github/workflows/deploy.yml 

#### Staging: 
Branch: Staging
Hosted: Cloudflare pages

Deploy is done through a Cloudflare worker + wrangler. You can find the config file in /wrangler.jsonc & cfbuild.sh.

The site is behind an HTTP password (staging-worker.js). The username is `staging`; the password is the `STAGING_PASSWORD` secret on the `bettersaver-staging` Worker in the Cloudflare dashboard. Never commit it: this repository is public.

## Release

1. Branch off main
2. Develop feature
3. Merge into staging -> pushes to staging
4. All TinaCMS work will also be saved to staging as it only runs on staging
5. Merge staging into main to release to prod

### Build settings

In general, the build settings will look like so:

<img width="908" alt="hugo-build-settings" src="https://user-images.githubusercontent.com/3323181/198081223-c8830e49-2a77-4c7a-b1cf-bc9a44ca96cf.png">

### Environment variables

When setting up the Netlify/Vercel project, apply the `TINA_CLIENT_ID` & `TINA_TOKEN` environment variables from your [app.tina.io](https://app.tina.io) project. 

The Hugo theme in this starter also depends on using a specific version of Hugo. Set the following environment variable as well: `HUGO_VERSION`: `0.134.2`

## Learn More

To learn more about Tina, take a look at the following resources:

- [Tina Docs](https://tina.io/docs)
- [Getting Started Guide](https://tina.io/guides/tinacms/non-react-based-ssg/guide/)

You can check out the [Tina GitHub repository](https://github.com/tinacms/tinacms) - your feedback and contributions are welcome!
