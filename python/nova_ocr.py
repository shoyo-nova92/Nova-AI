"""Run PP-OCRv6 Medium on an in-memory tab image and return bounded text evidence."""
import contextlib
import json
import os
import sys

os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

def main():
    with contextlib.redirect_stdout(sys.stderr):
        import cv2
        import numpy as np
        from paddleocr import PaddleOCR

        engine = PaddleOCR(
            text_detection_model_name="PP-OCRv6_medium_det",
            text_recognition_model_name="PP-OCRv6_medium_rec",
            use_doc_orientation_classify=False, use_doc_unwarping=False,
            use_textline_orientation=False, device="cpu", cpu_threads=4,
            enable_mkldnn=False, text_det_limit_side_len=1024, text_det_limit_type="max",
        )
        if sys.argv[1:] == ["--warmup"]:
            image = np.full((160, 640, 3), 255, dtype=np.uint8)
            cv2.putText(image, "Nova OCR ready", (30, 90), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 2)
        elif len(sys.argv) == 3 and sys.argv[1] == "--desktop-image":
            image = cv2.imdecode(np.fromfile(sys.argv[2], dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise ValueError("Desktop screenshot PNG could not be decoded")
            longest = max(image.shape[:2])
            if longest > 4096:
                scale = 4096 / longest
                image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        else:
            image = cv2.imdecode(np.frombuffer(sys.stdin.buffer.read(4*1024*1024), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None or max(image.shape[:2]) > 4096:
            raise ValueError("Invalid screenshot dimensions")
        result = list(engine.predict(image))[0]
    lines = []
    for text, score, box in zip(result["rec_texts"], result["rec_scores"], result["rec_polys"]):
        if float(score) < 0.60 or not text.strip():
            continue
        points = np.asarray(box)
        bounds = [int(points[:,0].min()), int(points[:,1].min()), int(points[:,0].max()), int(points[:,1].max())]
        normalized = [round(coordinate / size, 3) for coordinate, size in zip(bounds, (image.shape[1], image.shape[0])*2)]
        lines.append({"text":text.strip()[:240],"confidence":round(float(score),3),"bounds":normalized})
    lines.sort(key=lambda row: (row["bounds"][1], row["bounds"][0]))
    if sys.argv[1:] == ["--warmup"] and not any("Nova OCR ready" in row["text"] for row in lines):
        raise RuntimeError("OCR warmup did not recognize its test label")
    print(json.dumps({"model":"PP-OCRv6 Medium","width":image.shape[1],"height":image.shape[0],"lines":lines}, ensure_ascii=True))

if __name__ == "__main__":
    main()
