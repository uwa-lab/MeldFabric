# Changelog

<!-- version list -->

## v0.1.2-beta.1 (2026-12-30)

### Bug Fixes

- **admin**: Keep dialogs open when dragging onto the backdrop
  ([`8ca724b`](https://github.com/uwa-lab/MeldFabric/commit/8ca724b2042f5a397b9e4ebeda58823fa0ca15d8))

- **admin**: Keep prompt version spacing consistent across screen sizes
  ([`ec24e39`](https://github.com/uwa-lab/MeldFabric/commit/ec24e393e1e92b3a92dbff5036f55541273828fc))

- **names**: Preserve user-defined names and reject invalid tool and prompt identifiers
  ([`59c200a`](https://github.com/uwa-lab/MeldFabric/commit/59c200aad76c43803c290a74cd3a82d9757455fa))

### Features

- **admin**: Display the running MeldFabric version in the sidebar
  ([`9a155b2`](https://github.com/uwa-lab/MeldFabric/commit/9a155b22c5268bae57ac8e1a0644d783c1bcc862))

- **admin**: Edit JSON values and organize structured output fields
  ([`fc62607`](https://github.com/uwa-lab/MeldFabric/commit/fc6260784287560b1c985f6defc874af74e12d73))

- **admin**: Edit output schemas and display structured playground results
  ([`fb6a844`](https://github.com/uwa-lab/MeldFabric/commit/fb6a8442846980c454fb6ec9b60ac40e09283fdd))

- **admin**: Render streaming Markdown replies in the endpoint playground
  ([`be510c1`](https://github.com/uwa-lab/MeldFabric/commit/be510c1810baca580527f40acc35f7c65ba3ac08))

- **admin**: Show MCP connection details and searchable tool parameters
  ([`1aa55bc`](https://github.com/uwa-lab/MeldFabric/commit/1aa55bc5b24f3ac35da9e2276a1c4e615a413b20))

- **admin**: Streamline model discovery, connection editing and inference settings
  ([`697a56c`](https://github.com/uwa-lab/MeldFabric/commit/697a56ca13ccaad109a563bd67e21dff38e15103))

- **admin**: Support typed JSON entries and custom field validation
  ([`59b7600`](https://github.com/uwa-lab/MeldFabric/commit/59b7600cc7c2012f0c78989b3c119b138adfafeb))

- **agents**: Enforce a shared JSON Schema for structured output
  ([`c69753e`](https://github.com/uwa-lab/MeldFabric/commit/c69753ebf090808401e7615fb2523c2e3b6ad4d9))

- **models**: Report response latency in connection tests
  ([`e35b498`](https://github.com/uwa-lab/MeldFabric/commit/e35b4987635dca83829ed3512866758ea014c74d))

### Refactoring

- **admin**: Adapt resource navigation and editor headings to available space
  ([`7e55712`](https://github.com/uwa-lab/MeldFabric/commit/7e557122eb76396330da7ab81358ecebc5a584a1))

- **admin**: Clarify structured output field options
  ([`ea657e6`](https://github.com/uwa-lab/MeldFabric/commit/ea657e6106bd300ced8ae0b9e962fe3a20f549f2))

- **admin**: Simplify console labels and runtime error messages
  ([`ecdfb30`](https://github.com/uwa-lab/MeldFabric/commit/ecdfb30649b08c57ed82553ad40ed7e449f922b2))

## v0.1.1 (2026-12-29)

### Bug Fixes

- **a2a**: Share scoped progress reads and verify cancellation across workers
  ([`a68f287`](https://github.com/uwa-lab/MeldFabric/commit/a68f287e44163408a352ce56210fbb39bfac6f23))

- **registrations**: Expose decorator options and preserve callable types
  ([`732f82e`](https://github.com/uwa-lab/MeldFabric/commit/732f82eaf6520d7b86e91e07ad7a4a85b889605a))

- **runtime**: Reconcile interrupted runs and honor concurrent cancellation
  ([`a09c948`](https://github.com/uwa-lab/MeldFabric/commit/a09c94856cf9033b2798a1df2cbcdfbeacf3b90d))

- **storage**: Reuse bounded agent database pools across event loops
  ([`8b85b9f`](https://github.com/uwa-lab/MeldFabric/commit/8b85b9f9f086bce98bb943bf195f3afeb1fc8fc6))

- **tools**: Reject invalid tool names and preserve bindings on rename
  ([`042e756`](https://github.com/uwa-lab/MeldFabric/commit/042e7568a899e8617a426735e96343f287156b99))

### Continuous Integration

- Bound workflow runtimes and fail fast on stalled tests
  ([`c4642ed`](https://github.com/uwa-lab/MeldFabric/commit/c4642ed6b3b203c635cd22f4b4118ebaa6d2f693))

- **quality**: Bound test runs and report stalled workers
  ([`129bd8b`](https://github.com/uwa-lab/MeldFabric/commit/129bd8b91d88463432be2bea377af2941b425b4e))

- **quality**: Exclude GitBook files from quality checks
  ([`f535658`](https://github.com/uwa-lab/MeldFabric/commit/f535658965feb77096a8ed5c2b53bc7083239f86))

### Documentation

- **gitbook**: Configure site synchronization
  ([`c72a613`](https://github.com/uwa-lab/MeldFabric/commit/c72a61397c18cec0ecb02cb9cb885efaa33f2ac9))

- **gitbook**: Document tool name validation and remove unused assets
  ([`992d6be`](https://github.com/uwa-lab/MeldFabric/commit/992d6be7695f30efe2fd33f78c6d750f34381dec))

- **gitbook**: Export documentation
  ([`a780a08`](https://github.com/uwa-lab/MeldFabric/commit/a780a080a859e85a5e7cfbe3689d7bd5ea6a3db9))

- **gitbook**: Remove obsolete changelog sync configuration
  ([`86001e1`](https://github.com/uwa-lab/MeldFabric/commit/86001e198da9957bde99f91497af0af5a15d0a5f))

- **gitbook**: Sync the release changelog and remove the duplicate README
  ([`e3661fb`](https://github.com/uwa-lab/MeldFabric/commit/e3661fb4b16fecd9fa0689d0b967f8216e94bf3b))

### Refactoring

- **runtime**: Coordinate inference leases and cancellation per worker
  ([`dcb37d1`](https://github.com/uwa-lab/MeldFabric/commit/dcb37d15f51c2d661c66e76219cc3a46671a4a5e))

### Testing

- Streamline browser and multi-process regression coverage
  ([`6909e35`](https://github.com/uwa-lab/MeldFabric/commit/6909e356695937cc3ed6902577e0ccfe7d710423))

## v0.1.1-beta.2 (2026-12-25)

### Bug Fixes

- **admin**: Explain registration conflicts across services sharing a database
  ([`f557ba1`](https://github.com/uwa-lab/MeldFabric/commit/f557ba13336354a5d83e3688d2fe68edc3faa31e))

- **admin**: Keep the deployment database available in storage selectors
  ([`3cc224c`](https://github.com/uwa-lab/MeldFabric/commit/3cc224c0ba4e1e4e9bccd0995ea20dc78e710190))

- **admin**: Refine HTTP startup settings and stabilize configuration previews
  ([`7bb5206`](https://github.com/uwa-lab/MeldFabric/commit/7bb52069c3a95f0baf71742cc8afa82edff05299))

- **storage**: Match MySQL's reflected default for revoked_by_publication
  ([`750b417`](https://github.com/uwa-lab/MeldFabric/commit/750b417ece3a4313fb5b056eb838d77ac54ad1a0))

### Continuous Integration

- **release**: Generate a GitBook timeline alongside the GitHub changelog
  ([`8d74147`](https://github.com/uwa-lab/MeldFabric/commit/8d741475cd665d897335c7f9f7e0d6c686d784fe))

### Documentation

- **changelog**: Restore missing beta.2 entries
  ([`4a3ccdc`](https://github.com/uwa-lab/MeldFabric/commit/4a3ccdc6f4ed3cf0816119c0a7d6dbd9daead116))

- **readme**: Update setup steps and database export terminology
  ([`d9d4bc1`](https://github.com/uwa-lab/MeldFabric/commit/d9d4bc13c902299b29ee00994d0ea8afbdb2c0de))

### Features

- **admin**: Preview configuration transfers and endpoint changes
  ([`d31c157`](https://github.com/uwa-lab/MeldFabric/commit/d31c1579b703da5556d95201db8fb6a37ff56739))

- **admin**: Select configuration dependencies and review import decisions
  ([`35931ae`](https://github.com/uwa-lab/MeldFabric/commit/35931ae1b8dcfa06bb79f49fb1fb7627f7b94bc8))

- **admin**: Show model providers first and clarify update and database export actions
  ([`f873fa2`](https://github.com/uwa-lab/MeldFabric/commit/f873fa2633c9fcd7efc730044f25da0f4d7baa2f))

- **admin**: Unify configuration backups and move database checks to diagnostics
  ([`10106d7`](https://github.com/uwa-lab/MeldFabric/commit/10106d7f878ecae04d60eaaafad8109d4218fc45))

- **config**: Replace database backups with encrypted configuration transfers
  ([`6b23bc3`](https://github.com/uwa-lab/MeldFabric/commit/6b23bc36eb57fcc234ca8bb3b908230525f699e9))

- **config**: Snapshot and restore the active workspace and its access settings
  ([`725ed62`](https://github.com/uwa-lab/MeldFabric/commit/725ed62dd88bc8c90da0d8d3fd578e85df0dc2a8))

- **config**: Support selective exports and version-based imports
  ([`a8f4274`](https://github.com/uwa-lab/MeldFabric/commit/a8f427416941ad151d854f6358f800dd2539adb4))

- **logging**: Record workspace activity and trace agent execution
  ([`471e4c3`](https://github.com/uwa-lab/MeldFabric/commit/471e4c3599a8705ee0ddea577ac8e9be48405da0))

- **logging**: Show named workspace events and enable console logs by default
  ([`0fec104`](https://github.com/uwa-lab/MeldFabric/commit/0fec104d472f7991b56c3d5b52f29c93d14d5fd5))

- **security**: Configure workspace encryption keys and remove stored admin key prefixes
  ([`8af8e92`](https://github.com/uwa-lab/MeldFabric/commit/8af8e92b440258cd226f8825e943195e0eaaf7fc))

### Refactoring

- **admin**: Share configuration details across import and export previews
  ([`ad7d324`](https://github.com/uwa-lab/MeldFabric/commit/ad7d32413ec3ec85066450499eea0ad34bcb9a93))

### Testing

- Isolate code registrations in CLI and browser tests
  ([`d5b8884`](https://github.com/uwa-lab/MeldFabric/commit/d5b888400c305e0e99c1a58c4b1aad56501b10dc))

- Streamline integration tests and run quality checks in parallel
  ([`067075b`](https://github.com/uwa-lab/MeldFabric/commit/067075b3983cadb1d37a1acf2aa3aa1345f9023a))

## v0.1.1-beta.1 (2026-12-23)

## v0.1.0 (2026-12-14)

### Bug Fixes

- **admin**: Show custom database URLs while editing
  ([`8f95859`](https://github.com/uwa-lab/MeldFabric/commit/8f958595328b3f5b5f3714e4cf3b9cfee8be390a))

- **ag-ui**: Preserve native text prompts for approval interrupts
  ([`2bacd4a`](https://github.com/uwa-lab/MeldFabric/commit/2bacd4a79cf77e4eb4e66dfd1073f04a5822c3e4))

- **api**: Return actionable validation and model errors
  ([`318405b`](https://github.com/uwa-lab/MeldFabric/commit/318405b10c96c91feec994aede6a9bf150a54d3c))

- **config**: Recover unreadable drafts and track publication separately
  ([`fc2cd12`](https://github.com/uwa-lab/MeldFabric/commit/fc2cd1281d94d3b05923f9c9dac9a1a9cd958280))

- **models**: Load responses dependencies only for responses models
  ([`0c9e17b`](https://github.com/uwa-lab/MeldFabric/commit/0c9e17b5ef937388e8b418e3f5fbe4ec85687e16))

- **release**: Format generated changelog before committing
  ([`b3b1c82`](https://github.com/uwa-lab/MeldFabric/commit/b3b1c82c2149e47ab76d8b94abe28e7e4b0ae8e7))

- **runtime**: Bind HTTP inference to the admitted configuration
  ([`416b6d7`](https://github.com/uwa-lab/MeldFabric/commit/416b6d7c390673f9537a8356bc9c5741b89a1b96))

- **runtime**: Persist terminal results under the thread lease
  ([`01d95a0`](https://github.com/uwa-lab/MeldFabric/commit/01d95a0bb377ef146718389930f567811c2821a5))

- **storage**: Preserve timestamps across database engines
  ([`3f53562`](https://github.com/uwa-lab/MeldFabric/commit/3f53562e6f1945fe523278d66700c35e0a2c3da9))

- **web**: Align catalog type tags with row actions
  ([`fb548f2`](https://github.com/uwa-lab/MeldFabric/commit/fb548f2ca4a95a78de50016526c66abbc7ad06ae))

- **web**: Align startup actions and show inline field locks
  ([`e5fc744`](https://github.com/uwa-lab/MeldFabric/commit/e5fc744dcbed25cf3ff54f14181ae50571696cb5))

- **web**: Group runtime console copy and actions
  ([`e4907da`](https://github.com/uwa-lab/MeldFabric/commit/e4907da3003bbb7a725957c3c02a54e833741a22))

- **web**: Remove duplicate extension instance counts
  ([`8579847`](https://github.com/uwa-lab/MeldFabric/commit/85798478d79def0208588220b2806d3b021c4d9c))

- **web**: Surface backend errors and preserve saved state
  ([`54b7833`](https://github.com/uwa-lab/MeldFabric/commit/54b783396c562d3c3df643be0b225e0efd64f159))

- **web**: Unify content spacing and scrolling across pages
  ([`b477520`](https://github.com/uwa-lab/MeldFabric/commit/b47752019bb4dbdb659911da348698a3d834bf99))

### Build System

- **storage**: Add Alembic authoring and migration checks
  ([`69f3401`](https://github.com/uwa-lab/MeldFabric/commit/69f34012cc815e1420a7f5d7ea351f70e2d5f05c))

### Documentation

- Explain control database upgrades and backup boundaries
  ([`660dc99`](https://github.com/uwa-lab/MeldFabric/commit/660dc997975e95b4af97e08180be3d3d42ee45d4))

- **cli**: Explain service startup and deployment options
  ([`b5bdf6f`](https://github.com/uwa-lab/MeldFabric/commit/b5bdf6f7d8fee19cecad2db20fb83c390971e410))

- **readme**: Simplify setup guide and add branded header
  ([`54ddef7`](https://github.com/uwa-lab/MeldFabric/commit/54ddef7915b92796376d25d5088038c5fb276c96))

### Features

- **a2a**: Replace private remote transport with A2A
  ([`1461ea7`](https://github.com/uwa-lab/MeldFabric/commit/1461ea79ca4f2e008f69b8f126c3cc9237510fb4))

- **cli**: Add serve command with capability loading
  ([`e1c7281`](https://github.com/uwa-lab/MeldFabric/commit/e1c72814ee6843bf71e4bd6b0d838ad6dd099489))

- **runtime**: Configure HTTP startup and management access
  ([`b3458be`](https://github.com/uwa-lab/MeldFabric/commit/b3458bee78a7e36c0b291052e05eb6c5cc4a7165))

- **storage**: Add Alembic control schema baseline
  ([`4aa2de9`](https://github.com/uwa-lab/MeldFabric/commit/4aa2de9b8c63bfe84b8a99bd885272e97ba018ea))

- **web**: Integrate MeldFabric logo and favicon
  ([`041405f`](https://github.com/uwa-lab/MeldFabric/commit/041405f5ca8d1bc83baea4ae46e52819630b8a56))

- **web**: Validate configuration forms and show endpoint key details
  ([`bb01884`](https://github.com/uwa-lab/MeldFabric/commit/bb01884529a2b1bbad4052fb5effddfa901089df))

### Refactoring

- Remove unstable integrations
  ([`50095e5`](https://github.com/uwa-lab/MeldFabric/commit/50095e5c211212653c7aad4f161803a960ea097b))

- **agents**: Compile targets independently of published endpoints
  ([`5f86434`](https://github.com/uwa-lab/MeldFabric/commit/5f864340b7b1c2ecb4fcddc0dde484e89338c420))

- **config**: Version configuration reads without rewriting history
  ([`509ac92`](https://github.com/uwa-lab/MeldFabric/commit/509ac92f426b08d21aed38a268f5ec0e673c38e1))

- **models**: Add model catalog and provider management
  ([`1219f69`](https://github.com/uwa-lab/MeldFabric/commit/1219f69342412701e177d4feef5be391713b43a3))

- **runtime**: Separate HTTP startup from workspace initialization
  ([`46fef3c`](https://github.com/uwa-lab/MeldFabric/commit/46fef3cff28ab64eede4e3cf0a8041526aa14453))

- **skills**: Add a skill library and per-agent mounting
  ([`95a0176`](https://github.com/uwa-lab/MeldFabric/commit/95a0176b7c09a95b6d3ca63276b7f10986d7ceb7))

- **storage**: Rebuild control database initialization and backups
  ([`7236d46`](https://github.com/uwa-lab/MeldFabric/commit/7236d4614ecf6df5e87ae44021da98c278cf7929))

- **storage**: Separate system and Agent databases
  ([`e6fe505`](https://github.com/uwa-lab/MeldFabric/commit/e6fe505881bf3314c383856234433caa59720f89))

- **storage**: Use Alembic for control startup and backups
  ([`69628ee`](https://github.com/uwa-lab/MeldFabric/commit/69628ee2f902e1cceb9b1d87b57c245c7fd2a5c5))

- **web**: Streamline admin copy and diagnostic status
  ([`f4a5444`](https://github.com/uwa-lab/MeldFabric/commit/f4a5444e6a002c303adedf67e2aa2b74bf4cc78f))

- **web**: Unify page headings and descriptions
  ([`15fc404`](https://github.com/uwa-lab/MeldFabric/commit/15fc404f38047e39f0e6295eac21f5180718cc7c))

### Testing

- **models**: Wait for switch saves to complete
  ([`ab10f73`](https://github.com/uwa-lab/MeldFabric/commit/ab10f73c26b2b34d6a5e22642b3bd4e8c79b356b))

## v0.1.0-beta.2 (2026-11-20)

### Bug Fixes

- **build**: Include admin assets in distributions
  ([`76d7c0e`](https://github.com/uwa-lab/MeldFabric/commit/76d7c0e212c227cb8cd1ff167f4fff084cb954e0))

- **ci**: Publish releases from branch context
  ([`58c0ede`](https://github.com/uwa-lab/MeldFabric/commit/58c0edeb513b15752dddd6ae62a4d5447931f8be))

### Refactoring

- **web**: Standardize editor models and quality checks
  ([`7e17256`](https://github.com/uwa-lab/MeldFabric/commit/7e17256e3b0d7722d7b8a6fe88a568a2c8e8f930))

## v0.1.0-beta.1 (2026-11-20)

### Chores

- **ci**: Pin action runner on ubuntu-24.04 and update semantic rule
  ([`779de15`](https://github.com/uwa-lab/MeldFabric/commit/779de1567e252fcbb8a36a5c3a17365137884012))

### Update

- Initial MeldFabric release
  ([`7dff909`](https://github.com/uwa-lab/MeldFabric/commit/7dff909bf13ec1024941c7548861e33def97f87a))
