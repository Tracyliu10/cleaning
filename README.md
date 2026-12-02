# 清洁调度台 · 本地测试版

Python 3.9+。租客和 CM 可直接下单。成员统一从「登录」进入对应工作台。页头的 CN／EN 切换适用于全部页面，语言选择保存在当前浏览器。

在本目录启动本地服务前，先设置管理员密码：

```sh
read -rs CLEANING_ADMIN_PASSWORD
export CLEANING_ADMIN_PASSWORD
python3 server.py
```

执行第一行后输入自选管理员密码，再按回车。打开 http://127.0.0.1:8765 ，用 `admin` 和该密码登录。可用 `CLEANING_ADMIN_USER` 指定不同的管理员账号。管理员可以创建 CM、后勤、清洁团队、HO 或销售账号，清洁团队账号须绑定所属团队。创建的成员账号和订单保存在同目录的 SQLite，成员密码以加盐哈希保存。旧的环境变量测试账号配置仍可使用。

日期范围含首尾两天，已排班以计划开始日期为准，待排班以可进场日期为准。

## 导入公司 GitHub

解压源码包，进入 `cleaning-dispatch` 目录。在公司 GitHub 组织下创建一个空的私有仓库，然后运行：

```sh
git init -b main
git add .gitignore README.md index.html server.py
git commit -m "Add cleaning dispatch application"
git remote add origin YOUR_PRIVATE_REPOSITORY_URL
git push -u origin main
```

把 `YOUR_PRIVATE_REPOSITORY_URL` 换成公司私有仓库的克隆地址。包内只含源码和说明，无订单数据库、付款截图或真实账号。正式测试账号配置放在服务器的环境变量或密钥管理服务中。

## 新域名和部署

应用没有绑定域名。公司确定新域名后，在应用托管平台添加该域名，按平台给出的记录值在域名注册商的 DNS 控制台配置记录，并启用 HTTPS。若使用自管服务器，可用 HTTPS 反向代理把该域名的流量转发至同机的 `127.0.0.1:8765`。应用和数据库目录需由部署负责人配置持久存储和备份。

这一版便于内部验收。对公网开放前，需完成生产登录限流及管理员凭据管理、公开表单防滥用、私有附件存储、部署及数据恢复测试。GitHub 仓库用于交付代码，应用由另行配置的服务器或托管平台运行。
