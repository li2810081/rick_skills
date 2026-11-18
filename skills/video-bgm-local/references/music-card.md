# 音乐卡片与提示词写法

## 一、为什么必须先写卡片

直接丢一句"做个欢快的音乐"给模型，出来的一定是不知所谓的通用轻音乐。卡片的作用是把模糊需求锁成可验收的 9 个字段，生成前先自己检查一遍。

## 二、卡片模板

```
【用途】短视频 BGM / 宣传片 / 直播循环 / 播客片头
【投放位置】抖音竖屏 / 视频号 / 官网 / 展会
【时长】25 秒（与视频一致）
【情绪】前段克制、中段抬升、结尾收干
【曲风】electro-funk / cinematic / acoustic
【节奏】120 BPM，四四拍，重音在 1、3 拍
【乐器】钢琴、弦乐、电子鼓、金属敲击
【人声】无（纯音乐）
【上面是否有口播】有 → 中频留空，BGM 压在 -20dB 左右
【要避开】人声、突然的重低音、结尾渐弱拖沓
```

## 三、转换成 caption 的规则

**用英文**，模型对英文更稳。结构固定：

`曲风 + 乐器 + BPM + 情绪走向 + 混音要求 + 人声声明 + 用途`

### 可直接复用的句式

**企业/背书片（稳、可信）**
```
Calm corporate documentary bed, warm and trustworthy. Soft felt piano, sustained strings, gentle low pulse, 88 BPM. Restrained opening, slow steady build, clean resolve. No vocals, leaves room for narration, polished wide mix.
```

**电商前三秒（钩子）**
```
Punchy modern electronic, tight drums, plucky synth, 128 BPM. Immediate energy from the first beat, short lift into a drop, crisp ending. No vocals, loud and confident.
```

**欢快日常/vlog**
```
Bright cheerful ukulele and glockenspiel, light claps, 125 BPM, playful and sunny. Steady happy groove throughout, clean mix, loopable, no vocals.
```

**鬼畜/搞笑**
```
Quirky comedic loop, staccato brass and woodblock, 140 BPM, exaggerated accents, sudden stops. No vocals, punchy, designed for fast hard cuts.
```

## 四、关键词对照表

| 想要 | caption 里写 |
|---|---|
| 抬升感 | `slow build` / `lift into a drop` / `rise` |
| 循环 | `loopable` / `seamless loop` |
| 给旁白留位 | `leaves room for narration` / `space for voice` |
| 干净收尾 | `clean resolve` / `crisp ending` |
| 不要人声 | `no vocals` / `instrumental only` |
| 不要重低音 | `no heavy sub bass` |
| 不要拖尾 | `no fade out` |

## 五、duration 与节奏的配合

| 视频时长 | 建议 BPM | 说明 |
|---|---|---|
| 15–25 秒 | 120–130 | 4–8 个强拍落点，好卡点 |
| 30–45 秒 | 100–115 | 有空间做一次抬升 |
| 60 秒+ | 90–100 | 需要两个段落，避免单调 |

卡点换算：`拍长(秒) = 60 / BPM`。120 BPM → 每拍 0.5 秒；卡点剪辑用 0.5 / 1.0 / 0.25 秒的整数倍。

## 六、一次出多条

同一张卡片跑 2–3 个不同 seed，让用户挑。生成是随机的，第一条不一定最对味。命名带上 seed 便于回溯：

```
cheerful_25s_s111.flac
cheerful_25s_s222.flac
```
