# muse-windows-pairing

Windows PC を Muse アプリと BLE ペアリングするツール。公式 SDK には
Windows 用のペアリング実装が存在しない（`muse-client` は macOS のみ、
`musegadget` は BLE 付き Linux のみ）ため、公開 SDK のペアリング
プロトコルをそのまま使い、BLE ペリフェラル側だけ Bumble + USB
Bluetooth ドングルで実装した。

ペアリングは初回のみ必要。ペアリング済みの認証情報があれば、保存された
認証情報を使って Gadget SDK プロトコルでチャットできる。

## 実機検証済み

2026-12-26、Windows 11 + TP-Link UB500 ドングル + iPhone の Muse
アプリで、ペアリングが最後まで完了することを確認した。フローは
`get_device_info` → `pairing_client_hello` → `pairing_ready` →
暗号化された `pairing_client_finished` → アプリ側の承認 →
`wifi_scan` → `provision_v2` → `wifi_connected` → `auth_ok` で、
認証情報が `%LOCALAPPDATA%\MuseGadgetPair\pairing.json` に保存された。

## 前提

- Windows 10 / 11（64 ビット）
- Python 3.11 以上（3.14.5 で動作確認済み）
- **専用の USB Bluetooth ドングル**。実績あり：
  - TP-Link UB500（Realtek RTL8761BU、VID:PID `2357:0604`）— ファームウェアが必要（後述）
  - CSR8510 チップのドングル
  - 内蔵 Bluetooth は Windows が使っているため奪えない。ドングルは
    WinUSB に紐付けている間、Windows から見えなくなる。ペアリング中は
    そのドングル経由のスピーカーやイヤホンは使えなくなるので注意。
    ペアリングが終わったらドライバを元に戻せる（後述）。
- Zadig でドングルを **WinUSB** ドライバに紐付けること（Bumble が
  libusb 経由で HCI を開くため）。内蔵アダプタには適用しないこと。
- Muse アプリ（スマホ側）で **開発者モード** と **「コミュニティデバイスを
  許可」** を ON にしておくこと。
- gadgets.muse.ai で発行した **SDK トークン**。

## インストール

```powershell
git clone https://github.com/nezumi0627/muse-windows-pairing.git
cd muse-windows-pairing
python -m venv .venv
.venv\Scripts\activate
pip install .
```

### Windows の Python まわりでつまずいたら

- `pip install` が `Fatal error in launcher: Unable to create process`
  で失敗する場合：`pip.exe` のランチャーが壊れている（Python の場所が
  変わったときによくある）。`python -m pip install .` を使うこと。
  `.` を忘れずに。
- `python` が devkitPro の MSYS2 の Python（pip なし）を指している場合：
  `py` ランチャーで Python 3.11 以上を指定する（`py -m pip install .`）。
  フルパスで指定してもよい。
- `py --list` で入っている Python のバージョンを確認できる。3.14 でも
  動く。3.11 を入れ直す必要はない。

## 手順

### 1. ドングルを WinUSB に紐付ける（Zadig）

1. Zadig（https://zadig.akeo.ie/）を**管理者として実行**する。
2. Options → List All Devices にチェックを入れる。
3. 一覧からドングルを選ぶ（例：TP-Link Bluetooth USB Adapter）。
   **ロジクールの LIGHTSPEED Receiver やキーボードの受信機を選ばないこと。**
   ドライバを変えるとマウスやキーボードが動かなくなる。
4. 右側のドライバを WinUSB にして Replace Driver を押す。
5. 「The driver was installed successfully」と出れば完了。ドングルを
   一度挿し直す。

### 2. Realtek ドングルのファームウェアを入れる

Realtek チップのドングル（UB500 など）は、ファームウェアがないと
BLE の広告が電話に届かない。PC のログに
`Firmware file rtl8761bu_fw.bin not found` と出ていたら、ファームウェア
を入れること。

```powershell
curl -L -o rtl8761bu_fw.bin https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain/rtl_bt/rtl8761bu_fw.bin
```

`muse-win-pair` を実行するフォルダ（このリポジトリの直下）に置くこと。
Bumble はカレントディレクトリからファームウェアを探す。

> 注意：Bumble 0.0.236 の `bumble-rtk-fw-download` は
> `from tools import rtk_util` の import エラーで起動しないため、
> 上の curl で直接ダウンロードすること。

### 3. 準備を確認する

```powershell
muse-win-pair doctor
```

ドングルが見えていること（`USB Bluetooth HCI devices:` に
`2357:0604` などが出ること）と、`Online (api.muse.ai): yes` を確認する。

### 4. ペアリングする（10分間アドバタイズする）

管理者のコマンドプロンプトで実行する。

```powershell
muse-win-pair pair --transport usb:2357:0604
```

`--transport usb:2357:0604` はドングルを VID:PID で直接指定するもの。
`usb:0`（既定）は「最初の Bluetooth USB デバイス」を開くため、内蔵
アダプタがある PC では内蔵側を開こうとして失敗することがある。
自分のドングルの VID:PID は `doctor` の表示で確認すること。

SDK トークンを聞かれたら貼り付ける（画面には表示されない）。
`Advertising as MuseGadgetXXXXXX for up to 10 minutes.` と出れば、
スマホ側の番。

### 5. スマホ側でデバイスを選ぶ

Muse アプリで、設定 → デバイス → **開発者モード**を ON →
**コミュニティデバイスを許可**を ON → **デバイスを追加** →
一覧に出る `MuseGadgetXXXXXX` を選ぶ。

- 開発者モードの項目が見つからない場合：デバイス一覧の一番下まで
  スクロールしてみること。それでも見つからなければ、デバイスを追加
  から `MuseGadgetXXXXXX` を選ぶと警告が出て
  「Turn on developer mode and continue」ボタンが出るので、それを
  タップすれば開発者モードが ON になってそのまま進める。
- アプリ側で承認を済ませると、PC 側に `Paired.` と出て、認証情報が
  `%LOCALAPPDATA%\MuseGadgetPair\pairing.json` に保存される。
- 10分以内に選ぶこと。切れたら `pair` をもう一度実行する。

```powershell
# 状態を確認
muse-win-pair info

# ペアリングを解除（認証情報を削除。デバイス ID は残るので
# 再ペアリングでは同じ BLE 名になる）
muse-win-pair unpair
```

SDK トークンの渡し方（優先順）：`--sdk-token-file <ファイル>`、
環境変数 `MUSEGADGET_SDK_TOKEN`、状態ディレクトリの `sdk_token`
ファイル、なければ隠しプロンプトで入力。トークンは画面に表示しない。
状態ディレクトリは `--credentials-dir` または環境変数
`MUSEGADGET_STATE_DIR` で変えられる。

### 6. ペアリングが終わったらドングルを元に戻す

ペアリングは1回だけなので、終わったらドングルを通常の Bluetooth
アダプタに戻してよい。戻さないと Windows の Bluetooth が使えず、
スピーカーなどがつながらないままになる。

1. デバイスマネージャーを開く。
2. 「ユニバーサル シリアル バス デバイス」の下のドングル
   （例：TP-Link Bluetooth USB Adapter）を右クリック →
   デバイスのアンインストール。
3. 「このデバイスのドライバーを削除します」にチェックを入れて
   アンインストールする。
4. ドングルを抜いて、もう一度挿す。Windows が標準の Bluetooth
   ドライバを入れ直す。

認証情報は `%LOCALAPPDATA%\MuseGadgetPair\pairing.json` に残るので、
ペアリングが解除されることはない。

## トラブルシューティング

| 症状 | 原因と対処 |
| --- | --- |
| `LIBUSB_ERROR_NOT_SUPPORTED` | ドングルがまだ Windows 標準の Bluetooth ドライバのまま。Zadig で WinUSB に紐付けること。 |
| `LIBUSB_ERROR_ACCESS` | 権限不足。管理者のコマンドプロンプトで実行すること。管理者でも続く場合は PC を**再起動**（シャットダウンではなく再起動）してからもう一度試すこと。 |
| `LIBUSB_ERROR_ACCESS` が再起動後も続く | `usb:0` が内蔵アダプタを開いている可能性がある。`--transport usb:VID:PID` でドングルを直接指定すること。 |
| 電話にデバイスが出ない | Realtek ドングルはファームウェア `rtl8761bu_fw.bin` が必要。手順2を参照。PC のログに `loaded FW image rtl8761bu_fw.bin` と出れば読み込めている。 |
| 電話にデバイスが出ない（ファームウェアあり） | `pair` の10分の有効期限が切れていないか確認する。切れていたら `pair` をもう一度。PC 名を `MG-WIN` に変えると発見されるという現場報告もある（Bumble では未検証）。 |
| `the SDK token is not valid` | トークンの貼り付けミス。gadgets.muse.ai からコピーし直すこと。 |
| `pip install` が `Fatal error in launcher` | `pip.exe` のランチャーが壊れている。`py -m pip install .` を使うこと。 |
| `No module named pip` | `python` が MSYS2 の Python を指している。`py -m pip install .` を使うこと。 |
| ペアリング中にスピーカーなどが使えない | 仕様。ドングルを WinUSB にしている間、Windows はそのドングルを Bluetooth として使えない。手順6で元に戻すこと。 |

## ペアリング後のチャット

`muse-client chat` は macOS 専用のため、Windows ではそのまま使えない。
保存された認証情報（`%LOCALAPPDATA%\MuseGadgetPair\pairing.json`）
を使って Gadget SDK プロトコルで話すクライアントが別途必要。
プロトコルの詳細は公開 SDK（`facebookincubator/muse-gadget-sdk`）を参照。

## 仕組み

- ペアリング v5：P-256 ECDH + HKDF + AES-GCM レコード暗号化。スマホが
  セントラル、PC がペリフェラル。平文でできるのは `get_device_info` と
  `pairing_client_hello` のみで、`provision_v2` などは暗号化セッション
  必須。
- アドバタイズ：Flags + サービス UUID
  `7fdd3d1c-38ea-46cf-8b46-314ecf5f240c` + メーカー情報 `0xFFFF`/`0x00`、
  スキャンレスポンスに BLE 名 `MuseGadgetXXXXXX`。
- チャンク分割：`ble_framing` が MTU に合わせて分割・再組立する。
  **MTU は 256 に制限**している。SDK 既定の 512 バイト書き込みは
  Android 14+ が拒否する（`provision_v2` が大きいため）という現場報告
  があるため。
- `provision_v2` で渡されたデバイストークンは、保存前に Muse API
  （`GET /fetch_vms`）で検証する。VM が1つも取れなければ保存しない。
  実機ペアリング時にこの検証が通ることを確認済み。
- `pairing.json` は Linux SDK / `muse-client` と同じフィールド名なので、
  そのまま使い回せる。SDK トークン自体は `pairing.json` には書かず、
  先頭12文字のヒントだけを残す。

## 構成

```
src/muse_windows_pairing/
  cli.py               pair / unpair / info / doctor
  bumble_transport.py  Bumble GATT サーバー（ble_setup.Transport 実装）
  provision.py         fetch_vms 検証 + pairing.json 保存
  state.py             Windows の状態ディレクトリ・SDK トークン・保存形式
  network.py           オンライン判定（get_device_info / wifi_scan 用）
  _vendor/             SDK からそのまま持ってきた5ファイル（Apache-2.0）
                       （pairing.py, ble_framing.py, ble_setup.py,
                        identity.py, server_hosts.py）
tests/                 単体テスト + 偽スマホによる E2E テスト
```

## 検証済み / 未検証

検証済み（この VM、Bluetooth なし・実機なし）：

- `pytest` 28件全通過。SDK 公開のペアリング v5 ベクター5件を完全再現
  （トランスクリプトハッシュ、セッション鍵、client_finished 復号）。
- 偽スマホによる E2E：`get_device_info` → hello → client_finished →
  `wifi_scan` → `provision_v2` → `auth_ok` まで通り、`pairing.json`
  が正しい形式で保存される。平文の `provision_v2` は
  `error_encryption_required` で拒否される。
- アドバタイズバイト（26バイト）・GATT サービス/キャラクタリスティック
  UUID・MTU 256 制限・通知順序をフェイクデバイスで確認。
- CLI の `info` / `doctor` を実実行で確認。

検証済み（実機、Windows 11 + TP-Link UB500 + iPhone、2026-12-26）：

- スマホの Muse アプリが PC を発見し、ペアリングが完了すること。
  `pairing confirmed` → `wifi_connected` → `auth_ok` → `setup complete`
  まで確認。`provision_v2` の `fetch_vms` 検証も通った。
- Realtek ドングルはファームウェア `rtl8761bu_fw.bin` がないと
  電話に広告が届かないこと。

未検証：

- Android 14+ での `provision_v2` の 512 バイト超え書き込みは MTU
  256 制限で回避する設計だが、実機での確認はまだない。
- PC 名を `MG-WIN` に変えると発見されるという現場報告は、WinRT 実装の
  もの。Bumble のアドバタイズでは未検証。

## ライセンス

このプロジェクトのコードは MIT ライセンス（`LICENSE` を参照）。
ただし `src/muse_windows_pairing/_vendor/` 以下の5ファイルは Muse
Gadget SDK（Apache License 2.0）からのコピーで、Apache-2.0 のまま。
全文は `LICENSE-APACHE-2.0` を参照。詳細は `VENDORING.md` を参照。

## セキュリティ

- SDK トークンとデバイストークンは、画面・ログ・報告に出さない。
  表示するのはトークンの指紋（長さ + SHA-256 の先頭8文字）か、先頭
  12文字のヒントのみ。
- 状態ファイルは 0600（所有者のみ）で保存する。Windows では ACL が
  POSIX モードに完全には対応しないため、状態ディレクトリは自分の
  プロファイル配下（`%LOCALAPPDATA%`）に置くこと。
- `pairing.json` を他人に渡さないこと。渡すと、その人の PC からあなたの
  Muse にチャットできるようになる。
- これは非公式のツールです。Muse の公式 SDK・公式アプリとは関係ありません。
