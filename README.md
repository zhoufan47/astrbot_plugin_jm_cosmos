 <div align="center">🪐 JM-Cosmos</div>

<div align="center"><em>全能型 JM 漫画下载与管理工具</em></div>

<br>
<div align="center">

  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/VERSION-v1.13.0-E91E63?style=for-the-badge" alt="Version"></a>
  <a href="https://github.com/zhoufan47/astrbot_plugin_jm_cosmos/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-009688?style=for-the-badge" alt="License"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/PYTHON-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python"></a>
  <a href="https://github.com/AstrBotDevs/AstrBot"><img src="https://img.shields.io/badge/AstrBot-Compatible-00BFA5?style=for-the-badge&logo=robot&logoColor=white" alt="AstrBot Compatible"></a>
</div>

<div align="center">
  <a href="https://pypi.org/project/jmcomic/"><img src="https://img.shields.io/badge/JMCOMIC-≥2.7.14-9C27B0?style=for-the-badge" alt="JMComic"></a>
  <a href="https://github.com/botuniverse/onebot-11"><img src="https://img.shields.io/badge/OneBotv11-AIOCQHTTP-FF5722?style=for-the-badge&logo=qq&logoColor=white" alt="OneBot v11 Support"></a>
  <a href="https://github.com/zhoufan47/astrbot_plugin_jm_cosmos"><img src="https://img.shields.io/badge/UPDATED-2026.12.30-2196F3?style=for-the-badge" alt="Updated"></a>
</div>

<div align="center">

![Visitor Count](https://visitor-badge.laobi.icu/badge?page_id=zhoufan47.astrbot_plugin_jm_cosmos)
</div>

## ◎ 介绍

JM-Cosmos 是一个基于 AstrBot 开发的 JM 漫画下载插件，支持漫画搜索、预览、下载、PDF 转换与 QQ 发送
本仓库以[GEMILUXVII](https://github.com/GEMILUXVII)的[JM-Cosmos](https://github.com/GEMILUXVII/astrbot_plugin_jm_cosmos)项目的1.1.0版本为基础进行了优化和客制化修改

## ◎ 功能特性

### 核心功能

- 通过 ID 下载 JM 漫画并转换为 PDF
- 支持发送漫画前几页图片预览
- 支持搜索漫画、作者作品
- 支持获取漫画排行榜和随机推荐

### 高级功能

- 自动测试和更新可用域名
- 提供详细的 PDF 文件信息和诊断
- 可配置代理、Cookie 和线程数
- 智能适配各种命名格式的漫画目录
- 强大的错误处理和故障恢复能力
- 自动处理域名失效问题
- 线程池和内存优化
- 支持多种搜索格式和批量显示

## ◎ 安装方法

1. **下载插件**: 下载本插件到 AstrBot 的插件目录
2. **安装依赖**: 在终端中执行以下命令:
   ```bash
   pip install -r requirements.txt
   ```
3. **重启 AstrBot**: 确保插件被加载
4. **配置插件**: 所有配置可在 AstrBot 管理面板的"插件配置"中进行设置
5. **更新域名**: 使用以下命令更新可用域名:
   ```bash
   /jmdomain
   ```

## ◎ 命令列表

### 基础命令

- `/jm [ID]` - 按配置发送 PDF 或包含 PDF 的 ZIP
- `/jminfo [ID]` - 查看漫画信息
- `/jmlogin` - 登陆
- `/jmdomain` - 管理员自动检测并保存可用的 JM 网页镜像
- `/xp大调查 @用户` 调查某个用户的XP，可能会被LLM审核阻断
- `/jmupdate` 更新jm组件库，需要手动重启astrbot
### 搜索功能

- `/jmsearch [关键词] [序号]` - 搜索漫画
- `/jmauthor [作者] [数量]` - 搜索作者作品（显示前 N 部或详细信息）
- `/jmstat [TAG]` - 根据TAG 查询谁下载的最多


## ◎ 使用示例

### 下载与发送漫画

```
/jm 123456
```

### 自动更新镜像

管理员发送 `/jmdomain` 或 `/jmdomain update`。插件通过 jmcomic 查询发布页和永久入口，使用配置的代理匿名验证镜像首页。通过验证的域名会替换面板中的 `domain_list`，后续网页查询和下载立即使用新列表，无需重载。API 模式仅保存列表，不切换模式。检测超时或没有可用镜像时保留原列表。生存模式下仅提示错误。

### 搜索漫画

```
/jmsearch 关键词 1
```

搜索并获取第 1 个结果

### 搜索作者作品

```
/jmauthor そらもち 3
```

显示作者前 3 部作品列表

```
/jmauthor そらもち 1
```

显示作者第 1 部作品的详细信息（包含封面）


## ◎ 配置说明

插件使用 AstrBot 的官方配置系统，配置存储在 `data/config/astrbot_plugin_jm_cosmos_config.json` 中。

- **下载模式** `mode=html` 使用 `domain_list` 中的网页镜像，列表为空时由 jmcomic 选择。
  `mode=api` 使用 jmcomic 的 API 域名，忽略网页镜像。
- **代理设置** (`proxy`): HTTP 代理，如 http://127.0.0.1:7890
- **登录** 关闭 `is_jm_login` 时只使用 `avs_cookie`，支持 AVS 值或 `AVS=值; 其他键=值`。开启后只使用 `jm_username` 和 `jm_passwd`。手动执行 `/jmlogin` 只在登录成功后切换当前会话，重载后恢复面板配置。
- **线程控制** `max_threads` 为图片下载并发上限（1–50，默认 10）。多本漫画排队下载，章节依次处理。
- **封面** `show_cover` 控制详情、关键词搜索和作者单本详情。画风评估和 Discord 转发独立使用封面。
- **Discord** 同时开启 `is_discord_post` 并填写 `discord_poster_api_url` 后生效。兼容旧字段 `discord_post_api_url`，两个字段同时存在时以面板字段为准。
- **画风评估** `art_style_evaluate_enabled` 控制 `/jm` 下载后的评估，LLM 下载工具不触发。模型依次使用 `art_style_llm_provider_id`、`llm_provider_id` 和当前会话模型。
- **生存模式** `survival_mode` 只发送文件和错误提示，跳过 Discord、画风评估、标签推荐和查询类命令。
- **PDF 密码** `pdf_password` 默认是 `123`，留空关闭加密。加密依赖 `pikepdf`。
- **下载输出格式** (`output_mode`) 适用于 `/jm` 和 LLM 下载工具，生存模式下同样生效。Discord 转发仍使用 PDF。
  - `PDF`（默认）直接发送 `ID.pdf`。
  - `PDF+ZIP` 先生成 `ID.pdf`，再将它压缩为 `ID.zip`，只发送 ZIP。若设置了 PDF 密码，解压无需密码，打开 PDF 时需输入密码。
- **调试选项** (`debug_mode`): 调试模式开关

升级时请按 `requirements.txt` 更新依赖并重载插件。此版本使用 jmcomic 2.7.14 及以上版本的下载清单验证 PDF 是否生成。

## ◎ 文件结构

### 核心文件

- `main.py` - 插件入口点和命令注册
- `_conf_schema.json` - 配置模式定义（用于 AstrBot 管理面板显示）
- `requirements.txt` - 依赖库列表

### 数据目录

位于 `AstrBot/data/plugin_data/jm_cosmos/`:

- `downloads/` - 下载的漫画图片目录
- `pdfs/` - 生成的 PDF 和 ZIP 文件目录
- `covers/` - 漫画封面缓存目录
- `logs/` - 日志文件目录


## ◎ 常见问题

### 漫画无法下载或搜索失败

**可能原因:**

- 域名失效
- 网络问题
- 爬虫被识别

**解决方法:**

```
/jmdomain
```

### 403 错误或 IP 被禁止访问

**可能原因:**

- IP 地区限制
- 爬虫被识别

**解决方法:**

```
/jmconfig proxy 你的代理地址
```

## ◎ 注意事项

- 本插件仅供学习交流使用
- 请勿将下载的内容用于商业用途
- 大量请求可能导致 IP 被封禁
- 请遵守当地法律法规

## ◎ 更新日志

#### **v1.13.0** (2026-12-30)

新增管理员命令 `/jmdomain`，可自动检测并保存可用镜像。统一命令与 LLM 工具的下载流程，修复登录、封面、Discord 转发等配置问题。详见 [更新日志](CHANGELOG.md)。

#### **v1.1.0** (2025-09-20)

**重大功能更新**

- **全新三层下载回退机制** - 显著提高下载成功率

  - 直接客户端下载 → 强制域名配置 → 原始方法回退
  - 智能域名切换，自动处理失效域名
  - 增强的错误处理和重试逻辑

- **作者搜索功能大幅改进**

  - 支持显示作者前 N 部作品列表（如：`/jmauthor そらもち 3`）
  - 智能搜索格式选择，自动找到最有效的搜索方式
  - 优化搜索结果显示，提供更清晰的作品列表

- **资源管理全面优化**

  - 引入线程池管理，提供更好的并发控制
  - 优化内存使用，减少资源占用
  - 改进的客户端工厂模式，支持多域名管理

- **用户体验改善**

  - 更详细的调试信息和日志记录
  - 优化的进度提示和状态反馈

- **代码质量提升**
  - 大幅重构下载逻辑
  - 增强输入验证和异常处理
  - 添加更多调试工具和诊断功能

### **v1.0.7** (2025-06-01)

- 新增配置项 `show_cover`，支持控制是否在漫画信息和搜索结果中显示封面图片

### **v1.0.6** (2025-05-06)

- 更换文件发送方式，修复文件消息缺少参数问题

### **v1.0.5** (2025-05-05)

- 迁移到 AstrBot 官方配置系统，支持在管理面板中配置
- 修复了 API 兼容性问题，使插件适配 AstrBot 最新版本
- 优化了资源管理，现在正确使用 AstrBot 推荐的数据目录
- 改进了错误处理和日志记录
- 添加了线程监控功能，帮助分析性能问题

### **v1.0.4** (2025-05-05)

- 增加了智能目录识别功能，支持非标准命名的漫画目录
- 改进了图片统计逻辑，能正确统计主目录和子目录的图片
- 优化了`/jmpdf`命令，提供更详细的图片和章节信息
- 修复了部分漫画因目录命名问题无法使用`/jmimg`命令的问题

### **v1.0.3** (2025-05-04)

- 增强了错误处理
- 添加了调试模式
- 添加了网站结构变化的适配
- 修复了 PDF 文件传输失败问题
- 新增图片预览功能和 PDF 文件诊断
- 新增域名测试与自动更新功能

### **v1.0.2** (2025-05-03)

- 修复了 PDF 文件传输失败问题
- 新增图片预览功能和 PDF 文件诊断

### **v1.0.1** (2025-05-02)

- 增强了错误处理
- 添加了调试模式
- 添加了网站结构变化的适配

### **v1.0.0** (2025-05-01)

- 初始版本发布

## ◎ 许可协议

本插件采用 [GNU Affero General Public License v3.0 (AGPL-3.0)](https://www.gnu.org/licenses/agpl-3.0.html) 许可证。

## ◎ 致谢

本项目基于或参考了以下开源项目:

- [AstrBot](https://github.com/Soulter/AstrBot) - 机器人框架
- [JMComic-Crawler-Python](https://github.com/hect0x7/JMComic-Crawler-Python) - Python 爬虫
- [img2pdf](https://github.com/josch/img2pdf) - 图像转 PDF 工具
