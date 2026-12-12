# ADR-0011 文档解析：MinerU 适配 + 轻量降级 + 上传安全

## 背景
题库"文档解析（38 次）"问 PDF/表格/图片/OCR/版面。项目已有切块与索引，
缺"原始文档解析层"和文件上传管道。

## 决策
- `agent/rag/parsing/mineru.py`：HTTP 适配器（契约 `POST /parse`），
  服务端可包 MinerU；未配置 `SECOPS_MINERU_URL` 时明确不可用；
- `light.py`：txt/md 直接解码、pdf 走可选 pypdf；作为降级路径；
- `upload.py`：扩展名白名单、大小上限、basename 清洗、压缩包拒绝、
  文本字符上限（截断标记）、内存处理/调试临时文件 finally 删除；
- 解析失败自动降级并在结果里标 `fallback_used`。

## 取舍
MinerU 依赖重（PyTorch/OCR 模型），放独立容器；本机无服务时用降级路径，
保证离线测试与主链不受影响。解析质量指标（表格还原率）暂未量化。

## 验证
`tests/test_rag_parsing.py`（降级/校验/截断/清理/路径穿越）。
