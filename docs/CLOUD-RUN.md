# Cloud Run and Render deployment

This deployment opens a public judging demo of Findery. Each browser gets its own fictional campus workspace and can switch between owner, finder, and pickup desk. Use a single instance to keep a visitor’s temporary SQLite workspace on the same host. Workspaces reset when the instance restarts and expire after four hours. Use fictional details and photos for public demonstrations.

## Google Cloud Run

Use an authenticated Google Cloud account with deployment access to a billing-enabled project. In Cloud Shell, extract the ZIP, then run the following command in the extracted `Findery` directory. Replace the sample project ID with the actual one.

```bash
bash deploy-cloud-run.sh YOUR_PROJECT_ID us-central1
```

The script deploys the Dockerfile and checks the public endpoint. The printed HTTPS URL is the entry for the contest’s Cloud Run field. Deploying from source uses Cloud Run, Cloud Build, and Artifact Registry. Enable their APIs and grant the roles identified by the Cloud Run source-deployment guide if the project needs setup. The project is responsible for any incurred usage. The Dockerfile loads the optional profile automatically when model weights are included.

## Render

Connect the repository to a **Web Service**, set the language to **Docker**, and use the directory containing `Dockerfile` as the root. Use one instance and set the health-check path to `/healthz`. Render supplies `PORT` and `RENDER_EXTERNAL_HOSTNAME`; the app uses both automatically. Render issues an `onrender.com` URL. Use that URL if the contest accepts a general HTTPS demo link.

- [Cloud Run source deployment](https://docs.cloud.google.com/run/docs/deploying-source-code)
- [Cloud Run public access](https://docs.cloud.google.com/run/docs/authenticating/public)
- [Render Docker services](https://render.com/docs/docker)
- [Render hostname environment variable](https://render.com/docs/environment-variables#render_external_hostname)
