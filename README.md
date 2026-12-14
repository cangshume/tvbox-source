# tvbox-source

每日自动从上游同步 TVBox 配置文件及相关相对路径资源（`jar/`、`FTY/` 等），并为 `.jar` 自动计算并写入 `;md5;` 校验值，确保上游更新后电视盒可第一时间自动更新。

## 电视盒配置地址（任选其一）

- **GitHub Pages**：`https://cangshume.github.io/tvbox-source/config.json`
- **jsDelivr（Fastly）**：`https://fastly.jsdelivr.net/gh/cangshume/tvbox-source@main/config.json`
- **jsDelivr（Gcore）**：`https://gcore.jsdelivr.net/gh/cangshume/tvbox-source@main/config.json`

## 自动同步说明

- **定时同步**：每天北京时间 `04:00`（UTC `20:00`）由 GitHub Actions 自动执行 `sync.py`
- **手动触发**：可在仓库 **Actions → Sync TVBox Source → Run workflow** 随时立即同步
- **变更提交**：仅在配置或资源有变化时自动提交，并自动刷新 jsDelivr CDN 缓存
