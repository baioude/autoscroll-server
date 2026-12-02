# 部署到 Render：给 Android App 用的公网 HTTPS 授权服务

这是一份**可以直接上传到 Render（正规 PaaS）的完整目录**。按本文做完，你会得到一个
类似 `https://autoscroll-license.onrender.com` 的 HTTPS 地址，Android App 可以直接连它，
不用用户手动填服务器地址。

面向完全没有运维经验的人，请从第 1 步照着做，每一步都写清楚了。

---

## 最快路径（本地已准备好，你只剩 3 个动作）

本目录**已经是一个提交好的 git 仓库**（`main` 分支，24 个文件，无任何真实密钥）。
你只需要做下面 3 件事，其余都在下面各节有详细说明。

**动作 1 · 在 GitHub 建一个空仓库**

打开 <https://github.com/new>，Repository name 填 `autoscroll-server`，选 **Public**，
**三个初始化选项都不要勾**（Add a README / .gitignore / license 全部留空），
点绿色 **Create repository**。

**动作 2 · 把本目录推上去**

在电脑上打开终端，`cd` 到本目录，逐行执行（把「你的用户名」换成你自己的）：

```bash
git remote add origin https://github.com/你的用户名/autoscroll-server.git
git push -u origin main
```

电脑上没装 git？也可以在刚建好的仓库页面点 **uploading an existing file**，
把本目录的文件**按原目录结构**拖进去（含 `web/apk/app.apk` 和 `routes/`、`services/` 子目录）。

**动作 3 · 在 Render 创建服务**

登录 <https://dashboard.render.com> → 右上角 **New +** → **Blueprint** →
选刚建的 GitHub 仓库 → 识别出 `render.yaml` 后点 **Apply / Create Resources** →
在环境变量里给 `ADMIN_TOKEN` 填一个强随机值（生成命令见第 4 步）→ 等部署完成。

> `render.yaml` 必须位于**仓库根目录**，所以让本目录就是仓库根，不要外面再套一层文件夹。

部署完成后会给出 `https://autoscroll-license.onrender.com` 之类的地址。
自己先跑一次验证（免费层首次访问会休眠冷启动 30–60 秒，第一次超时是正常的）：

```bash
python verify_deployed.py https://autoscroll-license.onrender.com
```

8 项全 PASS 后，把域名发我，我来改 `ServerConfig.API_BASE_URL` 并重新打包发 v1.3.1，
App 里的付费按钮才会真正亮起来。

---

## 0. 为什么要换成 Render（背景，可略读）

之前用「免费分享链接」实测有三个绕不过去的问题：

1. 分享链接要求**先用浏览器打开带 `?sharecode=` 的完整链接**建立 cookie 会话，
   Android App 直接请求 `/api/*` 会被拦成 403「链接不完整」；
2. 平台转发时**占用 / 覆盖了 `Authorization: Bearer` 请求头**，导致所有需要设备鉴权的
   接口一律返回 1002（本地测试已证明服务端代码本身完全正常）；
3. 用的是 Flask 自带开发服务器 + 临时文件系统里的 SQLite，**不是正式运行方式**，
   进程一重启数据就丢。

正规 PaaS 提供平台赠送的 HTTPS 子域名、允许 App 直连、不干扰 `Authorization` 头、
可以用 gunicorn 正式运行，正好解决这三点。

本目录的运行代码是从 `autoscroll-server/runtime/` **逐字节复制**的（16 个文件，
SHA-256 全部核对一致），另加了 7 个部署/验证用文件：`requirements.txt`、`Procfile`、
`render.yaml`、`.env.example`、`.gitignore`、`verify_deployed.py`、本 `README.md`，
以及内置的 `web/apk/app.apk`（v1.3.0 安装包，国内手机下载不再依赖 GitHub）。
**没有**复制 `runtime/.env`（里面有演示密钥，禁止上传），仓库里只有不含真实值的 `.env.example` 模板。

---

## 1. 注册 / 登录 Render

1. 打开 <https://render.com>，点 **Get Started** 用 GitHub 账号注册并登录
   （用 GitHub 登录最省事，后面连仓库不用额外授权）。
2. 记好你的 GitHub 账号，下一步要用。

---

## 2. 把本目录推到 GitHub 仓库

Render 从 GitHub 拉代码部署，所以本目录必须先在一个 GitHub 仓库里。

**推荐做法（最省事）：把 `paas/` 目录本身当成一个新仓库的根目录。**

1. 在 GitHub 上点 **New repository**，建一个**空**仓库，例如叫 `autoscroll-server`。
   Public 或 Private 都行，**三个初始化选项都不要勾**（Add a README / .gitignore / license）。
2. **本目录已经在本地提交好了**（`main` 分支，24 个文件，无任何真实密钥），
   所以**不用再执行** `git init` / `git add` / `git commit`。在本目录打开终端，只需两条：

   ```bash
   git remote add origin https://github.com/你的用户名/autoscroll-server.git
   git push -u origin main
   ```

   把 `你的用户名` 换成你自己的 GitHub 用户名。

3. **如果 `git push` 要账号密码**：GitHub 不接受密码，需要 classic Personal Access Token
   （在 <https://github.com/settings/tokens> 生成，勾 `repo`），在密码栏粘贴 token 即可。
   不想碰命令行，也可以用第 1 步建的仓库页面里的 **uploading an existing file**，
   把本目录 24 个文件按原目录结构拖上去（含 `web/apk/app.apk` 与 `routes/`、`services/` 子目录）。

> **另一种做法**：如果你推的是整个大项目（仓库根目录不是 `paas/`），
> 那么后面创建 Web Service 时，必须把 **Root Directory** 填成
> `autoscroll-server/deploy/paas`，并且 `render.yaml` 需要放在仓库根目录或
> 在 Render 里手动指定 Blueprint 路径。对新手来说，直接用上面的「推荐做法」最不容易出错。

> 重要：**不要**把 `runtime/.env` 复制进来，也不要把任何填了真实密钥的文件提交到公开仓库。

---

## 3. 在 Render 创建 Web Service

有两种方式，任选一种。**方式 A** 更省事，**方式 B** 更贴近手动界面。

### 方式 A：用 Blueprint（推荐，一次建好）

1. Render Dashboard 右上角点 **New → Blueprint**。
2. 连接你的 GitHub 账号，选中上一步的仓库。Render 会自动读到仓库根目录的
   `render.yaml`，显示将要创建的服务 `autoscroll-license`。
3. 因为 `render.yaml` 里 `ADMIN_TOKEN` 用了 `sync: false`，Render 会**弹出一个输入框
   让你填这个值**（见第 4 步），填好后继续。
4. 点 **Apply** / 创建。Render 会自动开始构建和部署。

### 方式 B：手动 New Web Service

1. Render Dashboard 右上角点 **New → Web Service**。
2. 选中你的 GitHub 仓库，点 **Connect**。
3. 按下面逐项填写（与 `render.yaml` 完全一致）：

   | 项目 | 填什么 |
   | --- | --- |
   | Name | `autoscroll-license`（随便起，只影响域名前缀） |
   | Region | 默认即可（Singapore 对国内相对近些，可选） |
   | Branch | `main` |
   | Root Directory | 用了第 2 步「推荐做法」就**留空**；否则填 `autoscroll-server/deploy/paas` |
   | Runtime | `Python 3` |
   | Build Command | `pip install -r requirements.txt` |
   | Start Command | `gunicorn -w 2 -b 0.0.0.0:$PORT app:app` |
   | Instance Type / Plan | `Free` |
   | Health Check Path | `/api/health`（在 Advanced 里） |

4. 往下找到 **Environment Variables**，按第 4 步添加。

> 说明：`$PORT` 不用你填，Render 会自动注入；`app:app` 指向 `app.py` 里的模块级
> `app` 对象（`app = create_app()`）。`Procfile` 是给其它 PaaS 或手动部署用的备用入口，
> 内容与 Start Command 一致，Render 不用它也不会出错。

---

## 4. 填环境变量

在 Render 的 **Environment → Environment Variables** 里添加下面几项。
如果用方式 A（Blueprint），`SECRET_KEY` 等会自动带出，你主要需要填 `ADMIN_TOKEN`。

| Key | Value | 说明 |
| --- | --- | --- |
| `SECRET_KEY` | （方式 A 自动生成，勿手填） | 平台生成 base64 编码的 256 位随机值；手动方式可自己用命令生成 |
| `ADMIN_TOKEN` | **你自己生成的强随机值** | 见下方，**必须本人生成**，禁止用演示值、禁止提交到公开仓库 |
| `DATABASE` | 留空 | 留空即回退到运行目录 `data/autoscroll.db`（免费层不持久，见「诚实边界」） |
| `ORDER_EXPIRE_SECONDS` | `900` | 订单过期秒数 |
| `LOG_LEVEL` | `INFO` | 日志级别 |

**生成 `ADMIN_TOKEN`（在你自己电脑的终端里执行，把输出复制出来）：**

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

- 这个值是管理接口 `/api/admin/*` 的钥匙，**只放在 Render 的环境变量里**，
  不要写进任何文件、不要发到聊天里、不要提交到 GitHub。
- 留空 / 不填时，所有 `/api/admin/*` 一律拒绝，这是安全默认，普通用户接口不受影响。
- `SECRET_KEY` 若需手动生成：`python -c "import secrets; print(secrets.token_hex(32))"`。

> 改完环境变量后，Render 会自动重新部署一次，等它变绿（Live）再继续。

---

## 5. 部署，拿到你的 HTTPS 域名

1. 点 **Create Web Service**（或 Apply）后，页面会显示构建日志。
   看到 `pip install -r requirements.txt` 成功、gunicorn 启动、状态变成 **Live** 就成功了。
2. 页面顶部会给出你的公网地址，形如：

   ```
   https://autoscroll-license.onrender.com
   ```

   **把它记下来**，后面所有命令和 Android 改动都用它。Render 免费层自带 HTTPS 证书，
   不需要你自己买域名或配证书。

> 免费层会在一段时间无请求后**休眠**，第一次访问可能要等 30～60 秒冷启动。
> 第一次 curl 超时是正常的，等一会儿再试一次即可（详见「诚实边界」）。

---

## 6. 部署后用 curl 验证（务必做一遍）

在 macOS / Linux 终端，或 Windows 的 **Git Bash** 里执行。先把第一行换成你的真实域名：

```bash
BASE="https://autoscroll-license.onrender.com"
```

### 6.1 健康检查（无需鉴权）

```bash
curl -s "$BASE/api/health"
```

期望：`{"code":0,"status":"ok"}`

### 6.2 收费档位（不带 token，应返回 code=0 + 三档）

```bash
curl -s "$BASE/api/plans"
```

期望：`code` 为 `0`，`plans` 数组里正好 **3 档**：周卡 `W`（50 分）、月卡 `M`（150 分）、
年卡 `Y`（1000 分）。**不带 `Authorization` 头也能返回 0**，说明这个公开接口正常。

### 6.3 注册 → 验证回环（重点：验证 Bearer 头没被平台吃掉）

先注册，拿到服务端签发的新 token：

```bash
curl -s -X POST "$BASE/api/auth/register" \
  -H "Content-Type: application/json" \
  -d '{"device_id":"my-test-phone-001","platform":"android","app_version":"1.3.0"}'
```

期望：`{"code":0,"device_id":"my-test-phone-001","token":"一串很长的字符串"}`

把返回的 `token` 原样抄进下一行（**必须用这次返回的新 token**）：

```bash
TOKEN="把上一步返回的 token 粘贴到这里"

curl -s -X POST "$BASE/api/license/verify" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"device_id":"my-test-phone-001"}'
```

期望：`code` 为 `0`，`license` 是一个对象且 `valid` 为 `false`，形如
`{"code":0,"license":{"type":null,"expire_at":0,"server_time":<时间戳>,"valid":false}}`。
新设备还没买授权，`valid=false` 是正常的（`server_time` 是服务端当前时间，每次都不同）；
只要 `code=0` 就说明 token 与 device_id 校验通过。

> 两个关键点：① `device_id` 必须和注册时**完全一致**；② 必须用注册返回的**新 token**。
> 若这里返回 `1002`，说明 `Authorization` 头没传对或被中间层改写了 —— 这正是当初
> 换 PaaS 要排除的故障，请检查 `-H` 是否写对、域名是否是 Render 的 HTTPS 地址，
> 而不是任何分享链接。

### 6.4 下载页与版本信息（可选）

```bash
curl -s "$BASE/" | grep 1.3.0          # 下载页里应出现版本号 1.3.0
curl -s "$BASE/download/version.json"  # 应返回 version 1.3.0 的 JSON
```

本目录已内置 `web/apk/app.apk`（v1.3.0，880799 字节，SHA-256
`d177c5942478b5f113355a8d09a424a382a0c448606888fab7b9f509cae5a039`），
`web/apk/version.json` 的 `apk_url` 指向同源 `/download/app.apk`，下载页按钮
直接从本服务下载，**不经过 github.com**（国内手机访问不了 GitHub）。
复核：`curl -s "$BASE/download/app.apk" -o /tmp/a.apk && sha256sum /tmp/a.apk`。

---

## 7. 把域名写进 Android App，重新打包发版

App 里的服务器地址是**编译期常量**，不是让用户在界面上填的：

- 文件：`autoscroll-android/app/src/main/java/com/autoscroll/app/ServerConfig.kt`
- 当前是 `const val API_BASE_URL: String = ""`，即空值。空值会让 App 显示
  「服务未开通」并**禁用付费按钮**。

拿到 Render 域名后，把它改成（注意结尾的 `/api`，域名后不要带多余斜杠）：

```kotlin
object ServerConfig {
    const val API_BASE_URL: String = "https://autoscroll-license.onrender.com/api"
}
```

然后重新打包 APK 发版（可称为 **v1.3.1**）。这样用户装上新版本就直接连你的服务，
不需要手动填地址。以后换域名，同样只改这一处再发版即可。

> 改完请顺手用真机验证一次：打开 App 不再提示「服务未开通」，付费入口可点，
> `/api/plans` 能拉到三档价格。

---

## 8. 诚实边界（请务必逐条读完）

1. **Render 免费层会休眠。** 一段时间没有请求后实例被回收，下一次请求要冷启动，
   可能耗时几十秒，App 首次请求可能直接超时。表现为「第一次打开转圈 / 报错，
   再点一次就好」。要消除必须升到付费实例或加外部保活。

2. **免费层不提供持久磁盘，SQLite 数据在重启 / 重新部署后会丢。** `db.py` 默认把
   数据库写在运行目录 `data/autoscroll.db`，这在 PaaS 上是临时文件系统。
   因此**本部署只能用来验证链路是否打通，不能当正式授权数据库**：用户注册、
   已发放的授权、订单记录都可能随重启消失。正式使用需要购买 Render 的持久磁盘
   （并把 `DATABASE` 指到挂载点），或者改用 Render PostgreSQL / 其它托管数据库
   并相应改写 `db.py`、`config.py`。

3. **Render / Railway / Fly.io 都是境外节点。** 国内直连可能慢、抖动甚至偶发不通，
   免费层尤其明显。要稳定服务国内用户，最终仍需**国内云服务器 + 自己的域名 +
   ICP 备案**，本方案不能替代。

4. **真实收费还没接通。** 当前 `requirements.txt` 故意不装 `wechatpayv3` 与
   `python-alipay-sdk`，未配置任何商户号；下单、二维码、支付回调接口会返回明确错误
   （属预期行为），但 `/api/health`、`/api/plans`、注册 / 登录 / 查授权等链路完全可用。
   要真正收费还需要：微信支付商户号与 API v3 证书/密钥、支付宝「当面付」签约、
   公网可访问的回调 URL（notify_url），以及相应的合规与资质审核。届时把两个 SDK
   补回 `requirements.txt`，并在环境变量里填好商户配置。

5. **本目录是 `runtime/` 的副本，存在两处代码。** 16 个运行文件与
   `autoscroll-server/runtime/` 逐字节一致（SHA-256 核对通过）。**后续改服务端逻辑
   必须同步改这两处**，否则线上线下行为会不一致（`runtime/` 已部署在线上，请勿随意改动）。
   如果不想维护两份，正式部署可以直接以 `autoscroll-server/` 根目录为代码源，
   只把本目录的 5 个部署文件（requirements.txt、Procfile、render.yaml、
   .env.example、README.md）放进去即可。

---

## 9. 哪些事只能你本人操作

- 注册 Render / GitHub 账号，并把代码 push 到自己的仓库；
- 在 Render Dashboard 里创建服务、生成并填入 `ADMIN_TOKEN`（**强随机值，不能由别人代填、
  不能提交到公开仓库**）；
- 记下平台分配的 `https://xxx.onrender.com` 域名，并把它填进 Android 的
  `ServerConfig.API_BASE_URL`、重新打包发版；
- 若要长期正式运营：升付费实例 / 配持久数据库、国内服务器 + 域名 + ICP 备案、
  申请微信支付与支付宝商户资质并配置回调 URL。

---

## 10. 附：字段依据的官方文档

`render.yaml` 的字段名与取值不是凭记忆写的，依据：

- Blueprint YAML Reference（含完整示例文件）：<https://render.com/docs/blueprint-spec>
- Markdown 版：<https://render.com/docs/blueprint-spec.md>
- 官方 JSON Schema（`runtime`、`plan`、`envVars` 的枚举与说明）：
  <https://render.com/schema/render.yaml.json>
- Blueprint 使用方式：<https://render.com/docs/infrastructure-as-code>

其中：`services` 为顶层列表；web 服务 `type: web`、`runtime: python`（runtime 枚举含
`python`）、`plan: free`（serverPlan 枚举含 `free`）；`buildCommand`、`startCommand`、
`healthCheckPath` 均为合法 service 字段；`envVars` 条目支持 `key` / `value` /
`generateValue: true`（生成 base64 编码 256 位随机值）/ `sync: false`
（创建 Blueprint 时在 Dashboard 提示填入密钥，官方建议用于 secrets）。
