"""Camera frames decode off the UI thread and reuse one texture."""

from io import BytesIO

from kivy.base import EventLoop
from PIL import Image

from carveracontroller.addons.camera.CameraView import CameraView
from carveracontroller.addons.camera.Z1Camera import decode_camera_jpeg


def _jpeg(width, height, color):
    image = Image.new("RGB", (width, height), color)
    buf = BytesIO()
    image.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def test_decode_camera_jpeg_returns_rgb_pixels():
    width, height, pixels = decode_camera_jpeg(_jpeg(4, 2, (255, 0, 0)))
    assert (width, height) == (4, 2)
    assert len(pixels) == 4 * 2 * 3


def test_decode_camera_jpeg_rejects_garbled_bytes():
    try:
        decode_camera_jpeg(b"not-a-jpeg")
    except Exception:
        return
    raise AssertionError("expected decode to fail")


def test_camera_view_reuses_texture_while_size_holds():
    EventLoop.ensure_window()
    view = CameraView()
    first = decode_camera_jpeg(_jpeg(8, 6, (255, 0, 0)))
    view.show_frame(first)
    texture = view.texture
    assert texture is not None
    assert tuple(texture.size) == (8, 6)
    # CoreImage flips camera textures so the frame is not shown upside down.
    assert texture.uvpos == (0.0, 1.0)
    assert texture.uvsize == (1.0, -1.0)

    view.show_frame(decode_camera_jpeg(_jpeg(8, 6, (0, 255, 0))))
    assert view.texture is texture

    view.show_frame(decode_camera_jpeg(_jpeg(10, 6, (0, 0, 255))))
    assert view.texture is not texture
    assert tuple(view.texture.size) == (10, 6)
