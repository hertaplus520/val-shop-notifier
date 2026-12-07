# 用 cron-job.org 在每天 08:05 触发商店通知

先用配置助手完成个人私有仓库设置，确认仓库的「每日商店」工作流已启用。

## 1. 建立仅用于触发的 Fine-grained PAT

打开 GitHub 的 **Settings → Developer settings → Personal access tokens → Fine-grained tokens**，生成令牌。**Resource owner** 选择该仓库的所有者，**Repository access** 选择 **Only select repositories**，只选配置助手创建的个人私有仓库（通常是 `val-shop-personal`）。在仓库权限中只给 **Actions** 选 **Read and write**，保留 GitHub 自动添加的 **Metadata** 只读权限。[GitHub 创建令牌说明](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens#creating-a-fine-grained-personal-access-token)

## 2. 创建每天 08:05 的任务

在配置助手完成页点「一键复制准点触发 URL」，或替换下面 URL 中的 `{owner}` 和 `{repo}`。在 cron-job.org 创建任务，将执行频率设为每天 **08:05**，时区选 **Asia/Shanghai**。

```text
https://api.github.com/repos/{owner}/{repo}/actions/workflows/daily.yml/dispatches
```

在任务的高级设置中将 **Request method** 设为 **POST**，在 **Headers** 中添加下列三项。把 `<PAT>` 替换为刚生成的令牌。

```http
Authorization: Bearer <PAT>
Accept: application/vnd.github+json
Content-Type: application/json
```

在 **Request body** 中填写下面的 JSON。如果仓库默认分支改过名，把 `main` 换成实际分支名。

```json
{"ref":"main"}
```

## 3. 用 TEST RUN 验收

点击 **TEST RUN**，确认返回 **204 No Content**，再到个人仓库的 **Actions → 每日商店** 查看本次 `workflow_dispatch` 运行。204 表示 GitHub 已接收请求，推送结果以工作流运行记录为准。验证后保存并启用任务。[GitHub 触发接口](https://docs.github.com/en/rest/actions/workflows?apiVersion=2022-11-28#create-a-workflow-dispatch-event) · [cron-job.org 请求设置](https://cron-job.org/en/faq/)

GitHub Actions 在北京时间 **09:17** 仍有一次兜底。同一期商店已有 Issue 时，后续触发会跳过重复推送。
