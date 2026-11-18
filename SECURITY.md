# Security

LocalHarvest handles sensitive documents, so we treat anything that could expose them as a serious bug.

## Reporting a vulnerability

Please do not open a public issue. Report it privately through [GitHub's security advisories](https://github.com/LocalHarvestOrg/localharvest/security/advisories/new).

Include the version, your system, the steps to reproduce the problem and what an attacker could gain. Do not attach real documents. We aim to acknowledge reports within five working days and will tell you what we plan to do.

## What we especially want to hear about

- Page images, extracted data or file names leaving the computer without the user asking for it
- Network access while the **Offline** switch is on
- Another website or local user reaching the local API or a model server started by the app
- A crafted PDF, model file or download that runs code or writes outside its folder
- Downloads that are accepted without their checksum being verified

## Supported versions

Only the latest release gets security fixes. LocalHarvest is in beta and its installers are not code-signed yet. The checksum of each installer is shown on the [Releases page](https://github.com/LocalHarvestOrg/localharvest/releases).
