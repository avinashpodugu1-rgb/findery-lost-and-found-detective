# Vercel judging demo

The Vercel deployment uses the same browser interface, ownership workflow, and pretrained models as Findery. A Vercel Python Function serves the app and restores a browser’s synthetic workspace from private Vercel Blob. Workspace updates check the previous object version before committing. An expired workspace starts again with fictional seed reports.

## Project setup

1. Link the project directory with `vercel link` or import this GitHub repository into a Vercel project.
2. Connect a **private** Vercel Blob store to the production environment. The Python Function reads the store’s `BLOB_READ_WRITE_TOKEN` server-side. Set `FINDERY_BLOB_STORE_ID` to the connected store’s ID, such as `store_…`.
3. Generate a random 32-byte value and save the 64 hexadecimal characters as the sensitive production variable `FINDERY_STATE_KEY`. It derives a distinct proof key for each workspace. Keep this value stable across deployments.
4. Deploy with `vercel deploy --prod`. Open the production domain without signing in and test the owner-to-desk flow from the README.

The runtime uses the project and deployment hostnames provided by Vercel. For a different custom hostname, set `FINDERY_PUBLIC_HOST` to that hostname without a scheme. Each workspace expires after four hours. Use fictional material in the contest demo. The private store may retain expired snapshots until its operator removes them.

- [Vercel Python runtime](https://vercel.com/docs/functions/runtimes/python)
- [Private Vercel Blob](https://vercel.com/docs/vercel-blob/private-storage)
