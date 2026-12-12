"""Railway infrastructure for the MediaKeepa web service."""

from railway_sdk import define_railway, github, project, service

# Scope ownership to this service. Railway keeps its existing variables.
PARTIAL = "web"


@define_railway
def main(ctx=None):
    web = service(
        "web",
        source=github("haroldscode-oss/MediaKeepa", branch="main", checkSuites=False),
        build={"buildEnvironment": "V3", "builder": "NIXPACKS"},
        # Download progress and processing jobs live in this worker's memory.
        start="gunicorn -w 1 -b 0.0.0.0:${PORT:-8080} server:app",
        replicas={"us-east4-eqdc4a": 1},  # US East (Virginia)
        domains=["www.mediakeepa.com"],
    )
    return project("MediaKeepa", variables={"managed": False}, resources=[web])
