# EMBROIDERY-FABRIC-
As a 20 years experience embroidery manufacture, i wanna find one way to show how to make a new embroidery dsn . If u are dsner for fashion area, u can send email to sxeroad@gmail.com

## 绣花效果图

输入一个 DST 或 DSB 花样，再用一句话描述底布（颜色、材质、织法、手感），输出这朵绣花缝在那块布上的 PNG。默认是产品摄影的布光、有光泽的绣线。

```bash
pip install -r requirements.txt
python -m embroidery_render samples/flower.dst "米白色棉斜纹，细腻" -o 预览.png --threads "#2F6B45,#A82434,#C6A15A" --size 1200
```

面料可以中文或英文，例如「深蓝色牛仔」「黑色真丝缎」「浅灰色亚麻平纹，略粗糙」「navy cotton twill」。线色可以写在同一句里（「白棉布，绣线用大红和金色」），也可以用 `--threads`。没写线色时按黑、红、金、绿、藏青、白循环。`--size` 是图片长边，默认 1400。

`samples/flower.dst` 和 `samples/flower.dsb` 是同一朵山茶。`samples/preview-ivory-twill.png` 是上面那条命令的结果。

做不到的事：

- 只认扩展名 `.dst` 和 `.dsb`。DSB 按 Barudan 的「控制、Y、X」三字节来读，也认常见国产二进制花样里用额外标志位表示换色和剪线的写法。别的 DSB 方言不会整文件失败，认不出的记录会跳过。
- DST 本身不带线色。扩展文件头里的 `TC:` 会用上。
- 亮片命令会读进来，但不画。跳针不画。
- 这是程序画的效果图，不是实绣照片。 
