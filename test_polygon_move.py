import numpy as np
from models.document import Panel
from ui.photo_pipeline import render_photo, photo_geometry
from core.geometry import rect_to_polygon

img = np.random.randint(0, 255, (200, 200, 3), dtype=np.uint8)

photo = type('Photo', (), {
    'zoom': 1.0,
    'offset_x_mm': 0.0,
    'offset_y_mm': 0.0,
    'rotation_deg': 0.0,
    'fit': 'cover',
    'crop': (0, 0, 1, 1),
    'flip_h': False,
    'path': '',
    'effect': type('Effect', (), {'to_dict': lambda self: {}})()
})()

panel = Panel(x=10, y=10, w=60, h=80)
panel.shape = 'rect'
panel.photo = photo

print('=== Initial: rect panel at x=10 ===')
r = render_photo(img, photo, panel, 200, 200, 110)
print('Center pixel:', r[100,100])

panel.set_outline(rect_to_polygon(panel.bounds()))
print()
print('=== After set_outline ===')
print('Panel x,y,w,h:', panel.x, panel.y, panel.w, panel.h)
print('Panel bounds:', panel.bounds())

r = render_photo(img, photo, panel, 200, 200, 110)
print('Center pixel:', r[100,100])
print('Any non-white:', np.any(r < 255))

dx, dy = 40, 0
panel.polygon = [(x + dx, y + dy) for x, y in panel.polygon]
print()
print('=== After moving polygon (dx=40) ===')
print('Panel polygon:', panel.polygon)
print('Panel x,y,w,h still:', panel.x, panel.y, panel.w, panel.h)
print('Panel bounds:', panel.bounds())

r = render_photo(img, photo, panel, 200, 200, 110)
print('Center pixel:', r[100,100])
print('Any non-white:', np.any(r < 255))