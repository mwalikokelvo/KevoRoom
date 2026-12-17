# Supply-chain checklist

Run before adding any dependency, model, font, or vendored file, and
again at release. A "no" or an unknown stops the addition — the
license ledger (`kevoroom/safecore.py: license_entry`) refuses the
same things in code.

- [ ] Needed at all? Ponytail first: stdlib / platform / code we own.
- [ ] Source is the project's own (repo or official release), never a
      mirror, re-upload, or a link from a video description.
- [ ] Exact version pinned; SHA-256 recorded and verified on fetch.
      No floating "latest", no install scripts piping the network
      into a shell.
- [ ] License read, SPDX id in the ledger, obligations named; notice
      file bundled when the code is. Unknown/proprietary: never.
- [ ] Model weights are data only (.gguf/.safetensors, .onnx for
      ears), pinned hash, `trust_remote_code` off; pickle-family,
      executables, and archives refused.
- [ ] No postinstall/native code we have not read; transitive
      dependencies listed, not just the top one.
- [ ] Maintained, or small enough that we own it if it dies? A dead
      2,000-line dependency is a liability, a dead 50-line one is ours.
- [ ] Works offline; no telemetry, no account, no key, no phone-home
      (check the code, not the README claim).
- [ ] Size honest against the user's machines (8 GB laptop, phone
      storage); lazy-load anything heavy, on tap, with the size said.
- [ ] Update path: who notices a CVE, and does CI fail on a known
      vulnerable pin? Dependabot PRs get fixed, not ignored.
- [ ] Removal plan: one module boundary, so dropping it is a day,
      not a rewrite.
- [ ] Release: ledger re-checked against what actually shipped;
      checksums published with the artifacts.
