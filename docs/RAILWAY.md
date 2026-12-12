# Railway production deployments

The MediaKeepa project runs the `web` service in `production` at [www.mediakeepa.com](https://www.mediakeepa.com/). GitHub pushes to `main` deploy application code automatically. Railway stores the infrastructure settings applied by the CLI. When changing [.railway/railway.py](../.railway/railway.py), also review and apply an infrastructure plan.

## How production runs

- The Python configuration uses Railway's named partial `web`. It owns the web service and leaves environment variables under Railway's control. Keep secrets out of the repository.
- Use one replica in US East, Virginia (`us-east4-eqdc4a`) and one Gunicorn worker. Download progress, processing jobs, and temporary media are local to that worker. Running more workers requires shared job state and file storage.
- [nixpacks.toml](../nixpacks.toml) supplies Python, Node.js, FFmpeg, application dependencies, and the frontend build. Keep this file. The previous root `railway.toml` has been retired.

## Review and apply infrastructure changes

Install the [Railway CLI](https://docs.railway.com/cli) and use a Python 3.10+ virtual environment for the [Railway SDK](../.railway/requirements.txt). The migration used CLI 5.81.0 and Python 3.12. The CLI runs the authoring file with `python3`. On Windows, ensure `python3` resolves to your virtual environment and can import `railway_sdk`.

From the repository root, use an authorized deployment account and verify the production plan.

```sh
python3 -m pip install -r .railway/requirements.txt
railway login
railway link --project 112d1f94-a1b2-4bd2-9f55-be1504db4119 --environment production --service web
railway config plan --verbose
```

Check the project, environment, region, and proposed changes. Investigate unexpected deletions or variable changes before proceeding. For a reviewed change, run `railway config apply`, then `railway config plan --detailed-exit-code`. Exit code 0 means the live settings match the file. Use `railway config partials list` to confirm service ownership.

## Verify a release

1. Check `railway deployment list --limit 1` for the intended commit and a successful deployment. Confirm [the health endpoint](https://www.mediakeepa.com/ping) returns `status` of `ok`.
2. Test a video you can download. Verify the full MP4 contains audio and video and that the PNG opens. A preview alone does not verify file delivery.
3. Submit a small image to Background Remover and check the transparent PNG. Submit a short WAV to Audio Separator and check both stems and the ZIP.

For an application regression, redeploy the last working release. For infrastructure changes, review the previous working IaC configuration with `railway config plan` before reapplying it. See [Railway's Infrastructure as Code guide](https://docs.railway.com/infrastructure-as-code).
