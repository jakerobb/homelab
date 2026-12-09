# Home Assistant backup shrink explained (2026-11-09)

**Done (no change needed).** `ha-config-*.tar.gz` fell from about 20MB to 1.3MB on 2026-11-06. Comparing the 11-05 and 11-06 archives,
the difference is HACS: `custom_components/hacs/` (its frontend bundle and source maps are most of the size) and `.storage/hacs.*`
(including a 3.7MB `hacs.repositories`) are in 11-05 and gone in 11-06, replaced by `.storage/marketplace.*` files. The
backup CronJob didn't change (its manifest was last touched 2026-10-29). The cause is the HA 2026.11.0 upgrade: HACS became
a built-in "Marketplace" in that release ([release notes](https://www.home-assistant.io/blog/2026/11/04/release-202611/)). On the
pod's first start on 2026-11-05 14:54:08 it wrote `.storage/marketplace.*`, and the `custom_components/hacs` directory's mtime
changed a second later, i.e. HA migrated and removed the old integration itself. Custom components installed through HACS
(`ac_infinity`) are still there, and the entity registry and other `.storage` files are in every archive. Leftovers: an old
`.storage/hacs.critical` (harmless), and anything that referenced the `hacs` integration, such as a template using
`integration_entities('hacs')`, now has to use `marketplace`.
