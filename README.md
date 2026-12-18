# maa-sounaru-media

「まあ、そうなる。」の Instagram・Threads 用の動画置き場と、毎日 19:00 の投稿の仕組み。

- `schedule.json` … 日付ごとの回と投稿文（`C:\youtube_sleep\calmroom_shorts\build_social.py` が作る）。`enabled` が false の間は投稿しない。
- `videos/` … 動画。Instagram・Threads はこのアドレスから動画を取りに来る。
- `post.py` … 投稿の本体。`posted.json` に投稿済みを記録する。
- トークンは GitHub Secrets（IG_ACCESS_TOKEN / THREADS_ACCESS_TOKEN）。このリポジトリには置かない。
