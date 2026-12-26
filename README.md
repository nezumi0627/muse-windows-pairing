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

## 実機検証の記録（2026-12-26）

検証した環境：

- PC：Windows 11、Python 3.14.5（`py` ランチャー経由）、
  マザーボード ASUS PRIME H270-PLUS（オンボード Bluetooth なし。
  UB500 が PC 唯一の Bluetooth アダプタ）
- ドングル：TP-Link UB500（Realtek RTL8761BU、VID:PID `2357:0604`）
- スマホ：iPhone の Muse アプリ

当日の流れ（13:31–13:58）：

1. `pip install .` が `Fatal error in launcher: Unable to create process`
   で失敗。Python 3.11 の `python.exe` が
   `%LOCALAPPDATA%\Programs\Python\Python311\python.exe` に存在せず、
   `pip.exe` のランチャーが壊れていた。`py -m pip install .` で回避。
2. `python` が devkitPro の MSYS2 の Python
   （`c:\devkitPro\msys2\usr\bin\python.exe`、pip なし）を指していた。
   `py --list` で 3.14.5 が入っていることを確認し、3.14 で進めた。
   3.11 の入れ直しは不要だった。
3. `muse-win-pair doctor` でドングル（`2357:0604`）と
   `Online (api.muse.ai): yes` を確認。
4. 1回目の `pair`：`LIBUSB_ERROR_NOT_SUPPORTED [-12]`。ドングルがまだ
   Windows 標準の Bluetooth ドライバのままだった。Zadig で WinUSB に
   紐付けた（「TP-Link Bluetooth USB Adapter」を選択。ロジクールの
   LIGHTSPEED Receiver やキーボードの受信機は選ばないこと）。
5. 2回目の `pair`：`LIBUSB_ERROR_ACCESS [-3]`。管理者のコマンド
   プロンプトで実行しても同じエラー。`-v` のログでは、デバイスの
   open と設定の取得までは成功し、`claimInterface` で失敗していた。
   Windows の Bluetooth スタックがインターフェースを握ったままだった。
   PC を再起動（シャットダウンではなく再起動）したら解消した。
6. 再起動後の `pair`：`Firmware file rtl8761bu_fw.bin not found` の警告が
   出て、広告は出たが電話にデバイスが一切見えなかった。Realtek
   ドングルはファームウェアがないと BLE の電波が出ない。
   `bumble-rtk-fw-download` は Bumble 0.0.236 のバグ
   （`from tools import rtk_util` の import エラー）で起動しないため、
   kernel.org の linux-firmware から curl で直接ダウンロードして
   実行フォルダに置いた。
7. ファームウェアを入れて `pair` を再実行：`loaded FW image
   rtl8761bu_fw.bin` が出て、電話に `MuseGadgetXXXXXX` が見えた。
   アプリ側で承認し、`Paired.` まで到達した。

成功時のログ抜粋（BLE 名・ノード ID は伏せてある）：

```
INFO bumble.drivers.rtk: loaded FW image rtl8761bu_fw.bin
INFO muse_windows_pairing.bumble_transport: advertising as MuseGadgetXXXXXX (max MTU 256)
Advertising as MuseGadgetXXXXXX for up to 10 minutes.
INFO muse_windows_pairing.bumble_transport: phone connected (handle 24)
INFO muse_windows_pairing._vendor.ble_setup: RX action: get_device_info
INFO muse_windows_pairing._vendor.ble_setup: RX action: pairing_client_hello
INFO muse_windows_pairing._vendor.ble_setup: TX action: pairing_ready
INFO muse_windows_pairing._vendor.ble_setup: RX action: pairing_encrypted
INFO muse_windows_pairing._vendor.ble_setup: RX action: pairing_client_finished (encrypted)
INFO muse_windows_pairing._vendor.ble_setup: pairing confirmed (app consent)
INFO muse_windows_pairing._vendor.ble_setup: RX action: wifi_scan_result (encrypted #1)
INFO muse_windows_pairing._vendor.ble_setup: RX action: provisioning_v2 (encrypted)
INFO muse_windows_pairing._vendor.ble_setup: TX status (encrypted #2): wifi_connecting
INFO muse_windows_pairing._vendor.ble_setup: TX status (encrypted #3): wifi_connected
INFO muse_windows_pairing._vendor.ble_setup: TX status (encrypted #4): auth_ok
INFO muse_windows_pairing._vendor.ble_setup: setup complete
Paired.
  node id:  gadget-XXXXXX
  saved at: 2026-12-26T14:58:07+00:00
```

ペアリング後にドングルを元に戻す手順（手順6）も同日に実機で確認済み。
アンインストールして挿し直すと Bluetooth が戻り、スピーカーが再び
つながるようになった。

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
  変わったときによくある。実例：Python 3.11 の `python.exe` が
  `%LOCALAPPDATA%\Programs\Python\Python311\python.exe` に存在しなかった）。
  `python -m pip install .` を使うこと。`.` を忘れずに。
- `python` が devkitPro の MSYS2 の Python
  （`c:\devkitPro\msys2\usr\bin\python.exe`、pip なし）を指している場合：
  `py` ランチャーで Python 3.11 以上を指定する（`py -m pip install .`）。
  フルパスで指定してもよい。
- `py --list` で入っている Python のバージョンを確認できる。3.14 でも
  動く。3.11 を入れ直す必要はない。
- どの `python` が使われているか分からないときは `where python` と
  `py --list` で確認する。MSYS2 の Python や WindowsApps のスタブを
  掴んでいると、pip がなかったり起動しなかったりする。

## 手順

### 1. ドングルを WinUSB に紐付ける（Zadig）

1. [Zadig](https://zadig.akeo.ie/)を**管理者として実行**する。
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
Bumble はカレントディレクトリからファームウェアを探す。ドングルが
1本だけなら、コマンドでも落とせる（`pair` 実行時にも、ファームウェア
がなければ聞いてから落とす）。

```powershell
muse-win-pair firmware
```

> 注意：Bumble 0.0.236 の `bumble-rtk-fw-download` は
> `from tools import rtk_util` の import エラーで起動しないため、
> 上の curl か `muse-win-pair firmware` で直接ダウンロードすること。

### 3. 準備を確認する

```powershell
muse-win-pair doctor
```

ドングルが見えていること（`USB Bluetooth HCI devices:` に
`2357:0604` などが出ること）と、`Online (api.muse.ai): yes` を確認する。

成功したときの出力例（2026-12-26、Windows 11 + Python 3.14.5）：

```
muse-windows-pairing 0.1.0, Python 3.14.5 on win32
Bumble 0.0.236, cryptography 49.0.0
USB Bluetooth HCI devices: 2357:0604 (TP-Link UB500)
Firmware rtl8761bu_fw.bin: found (C:\Users\<ユーザー名>\Downloads\muse-windows-pairing\muse-windows-pairing\rtl8761bu_fw.bin)
Online (api.muse.ai): yes
state dir: C:\Users\<ユーザー名>\AppData\Local\MuseGadgetPair (exists: False)
pairing: gone
SDK token: none
```

### 4. ペアリングする（10分間アドバタイズする）

管理者のコマンドプロンプトで実行する。

```powershell
muse-win-pair pair
```

ドングルが1本だけなら、自動でそのドングルを選ぶ（`usb:VID:PID` で
直接指定する）。ドングルが複数ある場合は `--transport usb:VID:PID`
で選ぶこと。自分のドングルの VID:PID は `doctor` の表示で確認できる。

ペアリングを始める前に、Realtek ドングルのファームウェアがなければ
警告が出て、ダウンロードするか聞いてくる（`--fetch-firmware` を付け
ると聞かずに落とす。`--no-fetch-firmware` を付けると警告だけにする）。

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

2026-12-26 に実機で確認済み：この手順で Bluetooth が戻り、
スピーカーが再びつながるようになった。挿し直しても戻らない場合は、
デバイスマネージャーの Bluetooth の項目にアダプタが出ているか確認する。

認証情報は `%LOCALAPPDATA%\MuseGadgetPair\pairing.json` に残るので、
ペアリングが解除されることはない。

## トラブルシューティング

| 症状 | 原因と対処 |
| --- | --- |
| `LIBUSB_ERROR_NOT_SUPPORTED` | ドングルがまだ Windows 標準の Bluetooth ドライバのまま。Zadig で WinUSB に紐付けること。 |
| `LIBUSB_ERROR_ACCESS` | 権限不足。管理者のコマンドプロンプトで実行すること。管理者でも続く場合は PC を**再起動**（シャットダウンではなく再起動）してからもう一度試すこと。 |
| `LIBUSB_ERROR_ACCESS` が再起動後も続く | `usb:0` が内蔵アダプタを開いている可能性がある。`--transport usb:VID:PID` でドングルを直接指定すること。 |
| 電話にデバイスが出ない | Realtek ドングルはファームウェア `rtl8761bu_fw.bin` が必要。手順2を参照（`muse-win-pair firmware` で落とせる）。PC のログに `loaded FW image rtl8761bu_fw.bin` と出れば読み込めている。 |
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
  cli.py               pair / unpair / info / doctor / firmware
  bumble_transport.py  Bumble GATT サーバー（ble_setup.Transport 実装）
  provision.py         fetch_vms 検証 + pairing.json 保存
  state.py             Windows の状態ディレクトリ・SDK トークン・保存形式
  network.py           オンライン判定（get_device_info / wifi_scan 用）
  firmware.py          Realtek ファームウェアの確認・ダウンロード
  dongles.py           USB Bluetooth ドングルの検出・選択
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
- ペアリング後にドングルを元に戻す手順（手順6）で Bluetooth が戻り、
  スピーカーが再び使えるようになること。

未検証（0.2.0 の使いやすさ改善は、単体テストのみで実機では未確認）：

- ドングルの自動選択、ファームウェアの事前確認・ダウンロード
  （`muse-win-pair firmware`）、libusb エラーの案内表示。
  PC で `pip install .` し直してから使うこと。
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
