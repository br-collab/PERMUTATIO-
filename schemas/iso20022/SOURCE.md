# Where these schema files came from

Copied unmodified on 2 Dec 2026 from Bill's Project Atreides repository
(`br-collab/Project-Atreides`, commit `70935568a24556810fd98906b5ae252908665bcc`, folder `tests/fixtures/iso20022/`),
where they are held under the ISO 20022 notice reproduced in `NOTICE.md`. The
official source of every ISO 20022 message definition is https://www.iso20022.org/.

| File | SHA-256 |
|---|---|
| `head.001.001.04.xsd` | `73d68e98ec079806a23f37494ed47662a74cebfae91807bfbaacda3728d65796` |
| `pacs.002.001.16.xsd` | `fa35ba75f6f22654bf82eadef689cd0c95ab620a7683bbad7602cef665e7c2f6` |
| `pacs.008.001.14.xsd` | `e054014aabeb99ba0a59ddaaa9d925eb717f3c75e591551f246bddebc0764306` |
| `pacs.009.001.13.xsd` | `81b1fcedad68faae63f56424db2e39a3ce873cb4537b6a284e3fafd3fab9691b` |

Still needed for full validation (decision M1): the schema files for `pain.001`,
`pacs.004`, `camt.056`, `camt.029`, `camt.054` and `camt.053`, in the versions pinned
in `permutatio/messages/model.py` (`VERSIONS`). The build environment cannot reach
iso20022.org; whoever adds them records the source and hashes here.
