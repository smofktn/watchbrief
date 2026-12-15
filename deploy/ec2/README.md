# EC2の初回アプリ配置（Issue #154）

手元で `make build-ec2-release` を実行する。DB版25に対応する固定コミットから静的画面とLinux amd64のAPI・管理CLIを作り、コミットと各ファイルのSHA-256を同梱する。`make install-ec2-initial-release` はSSH別名 `watchbrief` へ転送し、全体と各ファイルのSHA-256を確認して `/opt/watchbrief/releases/<commit>` へ配置する。APIと画面で `/opt/watchbrief/current` を共有する。初回の配置先やリンクが存在する場合は停止する。

EC2では次の公開設定ファイルをroot所有で配置する。

| 元ファイル | 配置先 | 権限 |
|---|---|---|
| watchbrief-api.service | /etc/systemd/system/watchbrief-api.service | 0644 |
| start-api.sh | /usr/local/libexec/watchbrief/start-api.sh | 0644 |
| check-api-ready.sh | /usr/local/libexec/watchbrief/check-api-ready.sh | 0644 |
| api.env.example | /etc/watchbrief/api.env | 0600 |

DBのマウントunitはfstabから生成される。`systemctl show 'srv-watchbrief\x2ddb.mount' -p FragmentPath --value` で得たunitファイルとwatchbrief-api.serviceを `systemd-analyze verify` に渡す。検査後、`sudo systemctl daemon-reload` → `sudo systemctl start watchbrief-api.service` を実行する。

APIはPostgreSQLの後に非rootで起動し、127.0.0.1:8080で待ち受ける。`LoadCredential=` で受け取ったAPI用パスワードは、固定版APIの権限検査に合わせて、権限0700のサービス専用ランタイムディレクトリへ0600で複製する。停止するとsystemdがそのディレクトリを削除する。資格情報の交換後はサービスを再起動して新しいファイルを受け取る。

準備完了時は、認証情報なしの `GET /api/me` がHTTP 401を返す。journalへのログはunitで頻度を制限する。ログ容量の上限とOS起動時の動作は後続。HTTPS公開時は `APP_ORIGIN` を実際のHTTPS Originに設定する。

## nginxの内部確認用設定

[`nginx-watchbrief-internal.conf`](nginx-watchbrief-internal.conf) は、nginxの `http` ブロックから読み込むサイト設定。APIの内部試験用 `APP_ORIGIN=http://127.0.0.1:8081` に合わせ、nginxは `127.0.0.1:8081` で待ち受ける。既定サイトなど、別の設定が外部向けアドレスで待ち受けないことを起動前に確認する。

Ubuntuパッケージの初回導入はサービスの自動起動を抑止して行う。設定を `/etc/nginx/sites-available/watchbrief-internal` へroot所有0644で置き、`sites-enabled/watchbrief-internal` をそこへリンクする。Ubuntuの既定サイトへの有効化リンクだけを外し、元の設定ファイルは保持する。有効な設定は `sudo nginx -T` で、実際の待受は `sudo ss -ltnp` で確認する。

- `/api/` はGo APIへパスを保ったまま中継する。
- `/assets/` にファイルがなければ404を返す。
- 画面の深いURLは `index.html` を返し、Vue Routerが表示する画面を選ぶ。

配置後は `sudo nginx -t` で検査し、nginxを起動してEC2内の `http://127.0.0.1:8081` で確認する。深いURLで配備済みのHTMLが返ること、実在するJavaScriptファイルは200で欠けたファイルは404になることを確かめる。未認証の `/api/me` はGo APIと同じHTTP 401、別オリジンのPOSTはHTTP 403が期待値。
