-- 08/12/2026 (Claude, Anthony : « réduis encore » — quota Egress Supabase)
-- 1) Synchro des stocks pros : toutes les 30 min au lieu de 15 (appliqué via cron.alter_job).
select cron.alter_job(1, schedule := '7,37 * * * *');
-- 2) Reconstruction des pages (GitHub share-pages) déclenchée au plus toutes les 2 h (avant : 20 s).
--    Appliqué en migration share_pages_dispatch_throttle_2h_20261208 : private.request_share_pages_build,
--    seule la ligne « interval '20 seconds' » devient « interval '2 hours' ».
