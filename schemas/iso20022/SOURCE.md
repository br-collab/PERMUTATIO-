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

Added unmodified on 2 Dec 2026 from the official ISO 20022 catalogue
(https://www.iso20022.org/iso-20022-message-definitions), downloaded by Bill and
copied from his laptop. Two files were saved by the download as `camt.053.001.14_0.xsd`
and `camt.054.001.14_0.xsd`; they are stored here under their message names, with
content unchanged (the hashes below are of the files as downloaded).

| File | Catalogue link | SHA-256 |
|---|---|---|
| `pain.001.001.13.xsd` | https://www.iso20022.org/message/23503/download | `f6ab7c1763c0cf4e6f0fc61eb99e988fe1c243cc56a683ded9d25f71f6b305d9` |
| `pacs.004.001.15.xsd` | https://www.iso20022.org/message/23498/download | `d325d76d83a95087850919f9e19d9187da6d4534766e0049a6f97285364db7a1` |
| `camt.056.001.12.xsd` | https://www.iso20022.org/message/23492/download | `5a73711b0610d5bb39815b2965207a8fac11e6de4381cb48bf250cc34f8887c5` |
| `camt.029.001.14.xsd` | https://www.iso20022.org/message/23490/download | `eb460e99437aaac2c083a549aadaad6c3317835244ca4c833912a62cb1ce14aa` |
| `camt.054.001.14.xsd` | https://www.iso20022.org/message/23481/download | `39b183f6689a869e9e002051c9180b2f298005502718278ec931c8a920af9a60` |
| `camt.053.001.14.xsd` | https://www.iso20022.org/message/23480/download | `4115741fcd10b4fc804349f960ac3f14bd88870ef7af51105488a319295cedf4` |

With these, every message type PERMUTATIO builds validates against its official schema
(decision M1, closed). Whether these versions are the ones CBPR+ and Fedwire currently
run is decision M2, still open.
