# 索引表字段规范

## 两张表的分工

| 文件 | 粒度 | 产出方 | 用途 |
|---|---|---|---|
| `video_meta.csv` | 一条视频一行 | `scan_index.py` 自动 | 技术参数、关键帧时间戳缓存、增量指纹。**勿手改** |
| `index.csv` | **一条视频一个记录**（原始素材） | 大模型看批量拼帧后填 | **混剪时 AI 读它挑素材**，核心交付 |

## index.csv 表头（Mode A：原始素材，16 列）

| 列 | 类型 | 说明 |
|---|---|---|
| `file_id` | int | 对应 video_meta.csv |
| `filename` | text | 素材文件名 |
| `duration_s` | float | 视频总时长（自动） |
| `product_in` | float | **可用产品区间起点（秒）** |
| `product_out` | float | **可用产品区间终点（秒）** |
| `product_dur` | float | 自动 = out − in |
| `action` | text | 核心动作，必须具体：`双手把白色鞋垫横向拉伸开，展示乳胶弹性` |
| `shot_size` | enum | `大特写/特写/近景/中景/中近景/全景/远景` |
| `camera_type` | enum | `手持/固定/稳定器/云台` |
| `camera_move` | enum | `固定/推近/拉远/横摇/跟随/俯仰/晃动`（可写 `固定(轻微晃动)`） |
| `facing` | text | `面对镜头/侧对镜头/背对镜头` |
| `waste_ranges` | text | **废镜头区间**，分号分隔，如 `0-12;22-25.24` |
| `hud_text` | text | 画面叠加文字原样，如 `极限水深31.7M／水深0.5→5.2M` |
| `visual_score` | 1–5 | 画面质量，同模板择优用 |
| `use_flag` | enum | `Y/N/MAYBE`（Y=推荐采用，MAYBE=同 take 备选） |
| `note` | text | 同 take 关系、区间置信度、尺寸/基调问题等 |

### 关键原则

- `product_in/out` 与 `waste_ranges` 必须互补覆盖全片：`0..product_in` 与 `product_out..duration` 即废镜头。
- **被动拿着产品不算可用**，只有主动展示（拉伸/举示/正对镜头）才进 `product_in/out`。
- 同 take 的备选条 `use_flag=MAYBE`，`note` 写明与哪条同 take。

## index.csv 表头（Mode B：成片拆解，逐镜头）

仅当成片存在真实剪辑切点时使用：

| 列 | 说明 |
|---|---|
| `shot_id` | `S001`… |
| `file_id` / `filename` / `shot_no` | 来源与镜头序号 |
| `in_s` / `out_s` / `duration_s` | 镜头起止（须对齐关键帧整秒） |
| `shot_desc` | 画面描述 |
| `shot_role` | `hook/product/action/interaction/transition/detail` |
| `scene` / `subject` / `facing` | 场景、主体、朝向 |
| `has_text` / `hud_text` | 有无文字、文字内容 |
| `visual_score` / `use_flag` / `note` | 评分、采用、备注 |

## 产品识别铁律（打标前必做）

**必须先从路径提取产品与场景线索，禁止仅凭画面外形猜测。**

- 路径末级示例：`11月15日：潜水 乳胶差异化前三秒（通用）` → 产品=`乳胶鞋垫`、场景=`水下潜水`、用途=`差异化前三秒`。
- 本批素材实测：**绿色物件=产品包装盒**，**白色片状物=乳胶鞋垫本体**，黑色长条=潜水脚蹼（穿戴装备，非展示品）。
- 水下色偏会让颜色判断出错（蓝色环境下物件偏青绿），**颜色有争议时抽高清单帧确认，或直接问用户**。
- `action` 里产品主体必须出现，禁止"展示产品""手持物件"这类泛指。
