import collections
import threading
import time

import cv2
import numpy as np

from coordinate import MuMuCoordinate
from cv_utils import cv_imread, get_path
from hook import read_gauge_detail

BUTTON_IMAGES = ('u.png', 'd.png', 'l.png', 'r.png', 'feng.png', 'huo.png', 'lei.png', 'dian.png')
BUTTON_NAMES = ('up', 'down', 'left', 'right', 'feng', 'huo', 'lei', 'dian')


def check_image(image, ck_img, t):
    """模板匹配，返回 (是否匹配, x, y)，未匹配时坐标为 (0, 0)"""
    res = cv2.matchTemplate(image, ck_img, cv2.TM_CCOEFF_NORMED)
    loc = np.where(res > t)
    if len(loc[0]) > 0:
        return True, loc[1][0], loc[0][0]
    return False, 0, 0


class MatchBTN:
    """在归一化后的斩杀区中匹配八种按钮。"""

    BASE_WIDTH = 800
    TEMPLATE_SIZES = (40, 46)
    MIN_BUTTONS = 3
    MAX_BUTTONS = 8

    def __init__(self, settings):
        self.templates = []
        for name, file in zip(BUTTON_NAMES, BUTTON_IMAGES):
            gray = cv2.cvtColor(cv_imread(get_path('assets/' + file)), cv2.COLOR_BGR2GRAY)
            for size in self.TEMPLATE_SIZES:
                self.templates.append((name, size, cv2.resize(gray, (size, size))))
        self.conf = float(settings['detect_conf'])
        self.scale = self.BASE_WIDTH / settings['region'][0]

    def match(self, roi):
        """按安卓端的多模板峰值匹配方法，从左到右还原一排按钮。"""
        h, w = roi.shape[:2]
        width, height = round(w * self.scale), round(h * self.scale)
        if min(width, height) < min(self.TEMPLATE_SIZES):
            return []
        if roi.ndim == 3:
            roi = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        if (width, height) != (w, h):
            interp = cv2.INTER_AREA if self.scale < 1 else cv2.INTER_LINEAR
            roi = cv2.resize(roi, (width, height), interpolation=interp)

        hits = []
        for name, size, template in self.templates:
            if min(width, height) < size:
                continue
            scores = cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED)
            for _ in range(self.MAX_BUTTONS):
                _, score, _, (x, y) = cv2.minMaxLoc(scores)
                if score < self.conf:
                    break
                hits.append((score, x + size // 2, y + size // 2, name))
                scores[max(0, y - 18):y + 19, max(0, x - 18):x + 19] = -1

        kept = []
        for _, x, y, name in sorted(hits, reverse=True):
            if all(abs(x - kx) >= 28 or abs(y - ky) >= 28 for kx, ky, _ in kept):
                kept.append((x, y, name))
        if not self.MIN_BUTTONS <= len(kept) <= self.MAX_BUTTONS:
            return []
        ys = [y for _, y, _ in kept]
        if max(ys) - min(ys) > min(self.TEMPLATE_SIZES) // 2:
            return []
        return [name for _, _, name in sorted(kept)]


class Fish:
    """画面识别与钓鱼状态维护（后台线程逐帧处理 scrcpy 采集到的画面）"""

    KILL_TRANSITION = 3.5

    def __init__(self, settings):
        self.region = None
        self._init = True
        self.kill_br = None
        self.kill_tl = None
        self.is_swing = False
        self.swing_coord = None
        self.swing_check = True
        self.swing_size = None
        self.fish_size = None
        self.cy_br = None
        self.cy_tl = None
        self.force_tl = None
        self.force_br = None
        self.running = True
        self.image_lock = threading.Lock()
        self.image = None
        self.frame_version = 0
        self.capture_time = 0.0        # 最新一帧到达采集回调的时刻（perf_counter）
        self.frame_time = 0.0          # 最新已处理帧对应的采集时刻（perf_counter）
        self.processed_version = 0     # 已处理完的帧号（frame_version 由收流线程递增，可能还没算完）
        self.hook_pointer = None       # 提竿时机量条上的指针纵坐标，None 表示没出现量条
        self.hook_zones = []
        self.hook_x = None             # 量条实际横向范围 (x0, x1)
        self.marker = None             # 张力条上竖针（爆发点）的相对位置 0~1
        self._frame_event = threading.Event()
        self._recent_hook_frames = collections.deque(maxlen=4)
        self._last_hook_snap = 0.0
        self.thread_lock = threading.Lock()
        self.sets = settings
        self.coordinate = None
        self.kill_match = None
        self.finish_image = None
        self.swing_image = None
        self.swing_bright = None
        self._start_fish = False
        self._kill_res = []
        self._force = 0
        self._cy_progress = 0
        self.lock = threading.Lock()
        self.process_thread = threading.Thread(target=self.process_frame, daemon=True)
        self.process_thread.start()

    @property
    def force(self):
        with self.lock:
            return self._force

    @property
    def cy_progress(self):
        with self.lock:
            return self._cy_progress

    @property
    def kill_res(self):
        with self.lock:
            return self._kill_res

    @property
    def start_fish(self):
        with self.lock:
            return self._start_fish

    @property
    def start_kill(self):
        with self.lock:
            return bool(self._kill_res)

    def check_image(self, image, ck_img, t):
        return check_image(image, ck_img, t)

    def init_params(self):
        """首帧到达后，根据实际分辨率计算各识别区域的像素坐标并缩放模板图"""
        self.fish_size = (self.region[0] // 20, self.region[0] // 20)
        self.swing_size = (self.region[0] // 10, self.region[1] // 15)
        self.force_tl = self.coordinate.get_coordinate(*self.sets['process_tl'])
        self.force_br = self.coordinate.get_coordinate(*self.sets['process_br'])
        self.cy_tl = self.coordinate.get_coordinate(*self.sets['cy_tl'])
        self.cy_br = self.coordinate.get_coordinate(*self.sets['cy_br'])
        self.kill_tl = self.coordinate.get_coordinate(*self.sets['kill_tl'])
        self.kill_br = self.coordinate.get_coordinate(*self.sets['kill_br'])
        self.finish_image = cv2.resize(cv_imread(get_path('assets/finish.png')), self.fish_size,
                                       interpolation=cv2.INTER_LINEAR)
        self.swing_image = cv2.resize(cv2.cvtColor(cv_imread(get_path('assets/swing.png')), cv2.COLOR_BGR2GRAY),
                                      self.swing_size, interpolation=cv2.INTER_LINEAR)
        self.swing_bright = np.mean(cv2.cvtColor(cv2.resize(cv_imread(get_path('assets/swing.png')), self.swing_size,
                                                              interpolation=cv2.INTER_LINEAR),
                                                 cv2.COLOR_BGR2HSV)[:, :, 2])

    FILL_V = 195           # 填充部分的最低亮度：绿/黄/橙填充都在 212 以上，竖针针身不超过 190，空白轨道约 98
    DEFAULT_MARKER = 0.80  # 没检测到竖针时的爆发点位置

    def _bar_fill(self, image, tl, br):
        """进度条填充比例（0~1）：逐列看亮度，超过 FILL_V 的列算填充，取最右侧填充列的位置。

        填充是从左往右连续的，所以"最右填充列"就是当前值。
        """
        roi = image[tl[1]:br[1], tl[0]:br[0]]
        val = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)[:, :, 2] if roi.ndim == 3 else roi
        # 只看条的中间高度：上下描边亮度低，按整列算会把填充判成不亮
        h = val.shape[0]
        val = val[int(h * 0.25):max(int(h * 0.25) + 1, int(h * 0.8))]
        lit = (val >= self.FILL_V).mean(axis=0) >= 0.5
        idx = np.where(lit)[0]
        return (idx.max() + 1) / val.shape[1] if len(idx) else 0.0

    def _find_marker(self, image, tl, br):
        """找张力条上的竖针（爆发点，张力到此即断线）：一列明显偏暗、右侧几列偏亮。返回相对位置 0~1 或 None"""
        roi = image[tl[1]:br[1], tl[0]:br[0]]
        if roi.ndim != 3:
            return None
        col = np.median(cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)[:, :, 2], axis=0)
        for x in range(2, len(col) - 4):
            if col[x] < 125 and col[x + 1] - col[x] > 40 and col[x + 2] > 130 and col[x + 3] > 130:
                return (x + 2) / len(col)
        return None

    def detect_force(self, image):
        """鱼线张力（0~1），同时更新爆发点位置 self.marker"""
        if self.marker is None:
            self.marker = self._find_marker(image, self.force_tl, self.force_br)
        return self._bar_fill(image, self.force_tl, self.force_br)

    def detect_ciyu(self, image):
        """刺鱼（爆发）进度（0~1）"""
        return self._bar_fill(image, self.cy_tl, self.cy_br)

    def detect_finish(self, image):
        """是否处于遛鱼中：左上角出现沙漏图标。

        提竿时机量条顶端的图标也是同一个沙漏素材，但它在画面中间偏左（x≈0.33 宽），
        所以只搜索左上角区域（提速 ~20 倍且天然排除量条沙漏）。
        """
        h, w = image.shape[:2]
        roi = image[:max(self.fish_size[1] + 2, int(h * 0.30)), :max(self.fish_size[0] + 2, int(w * 0.26))]
        found, x, y = self.check_image(roi, self.finish_image, 0.75)
        return bool(found and x < w * 0.22)

    def detect_swing(self, image):
        """摆动提示是否点亮（黄色）"""
        tl = self.swing_coord[0]
        br = self.swing_coord[1]
        roi = image[tl[1]:br[1], tl[0]:br[0]]
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if self.check_image(gray, self.swing_image, 0.75)[0]:
            hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
            mask = cv2.inRange(hsv, (15, 70, 110), (35, 255, 255))
            return cv2.countNonZero(mask) / mask.size > 0.1
        return False

    def debug_frame(self, image):
        if self.sets['debug']:
            try:
                cv2.rectangle(image, self.force_tl, self.force_br, (255, 0, 0), 2)
                if self.marker is not None:
                    mx = int(self.force_tl[0] + self.marker * (self.force_br[0] - self.force_tl[0]))
                    cv2.line(image, (mx, self.force_tl[1]), (mx, self.force_br[1]), (0, 0, 255), 2)
                cv2.putText(image, f'force {self._force:.2f}  cy {self._cy_progress:.2f}', self.force_tl,
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
                cv2.imshow('debug', image)
                cv2.waitKey(1)
            except Exception as e:
                print(str(e))

    def init_frame(self, region):
        """首帧：记录分辨率（宽, 高），初始化坐标换算、按钮模板与各识别区域"""
        if self._init:
            self._init = False
            self.sets['region'] = (region[1], region[0])
            self.region = (region[1], region[0])
            self.coordinate = MuMuCoordinate(region[1], region[0])
            self.kill_match = MatchBTN(self.sets)
            self.init_params()

    def update_frame(self, frame):
        """采集后端帧回调（零延迟唤醒识别线程）"""
        if frame is None:
            return
        now = time.perf_counter()
        with self.image_lock:
            try:
                self.image = frame
                self.capture_time = now
                self.frame_version += 1
                self.init_frame(frame.shape[:2])
            except AttributeError as e:
                print(f'Frame processing error: {e}')
            except Exception as e:
                print(f'Unexpected error in update_frame: {e}')
        self._frame_event.set()

    def process_frame(self):
        """逐帧处理线程：事件唤醒零抖动 + 按阶段按需计算降 CPU"""
        count = 0
        last_version = -1
        kill_watch_until = 0.0
        previous_kill = []
        while self.running:
            try:
                with self.image_lock:
                    image = self.image
                    version = self.frame_version
                    cap_t = self.capture_time
                if image is None or version == last_version:
                    self._frame_event.wait(timeout=0.05)
                    self._frame_event.clear()
                    continue
                last_version = version
                count += 1
                if count % 2 == 1:
                    start_fish = self.detect_finish(image)
                    if start_fish:
                        kill_watch_until = cap_t + self.KILL_TRANSITION
                    candidate = self.match_kill(image) if cap_t <= kill_watch_until else []
                    with self.lock:
                        self._start_fish = start_fish
                        self._kill_res = candidate if candidate == previous_kill else []
                    previous_kill = candidate

                if self._start_fish:
                    force = self.detect_force(image)
                    cy = self.detect_ciyu(image)
                    with self.lock:
                        self._force = force
                        self._cy_progress = cy
                    self.hook_pointer = None
                    self.hook_zones = []
                    self.hook_x = None
                    if self.swing_check:
                        self.locate_swing(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
                    if not self.swing_check and count % 5 == 0:
                        self.is_swing = self.detect_swing(image)
                        with self.lock:
                            self._start_fish = self._start_fish or self.is_swing
                else:
                    ptr, zones, x_span = read_gauge_detail(image)
                    self.hook_pointer = ptr
                    self.hook_zones = zones
                    self.hook_x = x_span
                    if zones and cap_t - self._last_hook_snap >= 0.15:
                        self._last_hook_snap = cap_t
                        self._recent_hook_frames.append((cap_t, image.copy()))

                self.debug_frame(image)
                self.frame_time = cap_t if cap_t > 0 else time.perf_counter()
                self.processed_version = version
                if count > 60:
                    count = 0
            except Exception as e:
                print(f'Unexpected error in process_frame: {e}')
                continue

    def locate_swing(self, image):
        """首次找到摆动提示图标后记录其区域，并换算成相对坐标写入 settings['swing_p']"""
        if self.swing_check:
            res = self.check_image(image, self.swing_image, 0.75)
            if res[0]:
                self.swing_check = False
                self.swing_coord = ((int(res[1]), int(res[2])),
                                    (int(res[1] + self.swing_size[0]), int(res[2] + self.swing_size[1])))
                self.sets['swing_p'] = (round(int(res[1] + self.swing_size[0] // 2) / self.region[0], 4),
                                        round(int(res[2] + self.swing_size[1] // 2) / self.region[1], 4))
                print(self.swing_coord, self.region[0])

    def match_kill(self, image):
        """在斩杀区域内匹配按钮，给靠边的模板留出余量。"""
        h, w = image.shape[:2]
        pad = round(w * 0.025)
        x0, y0 = self.kill_tl
        x1, y1 = self.kill_br
        roi = image[max(0, y0 - pad):min(h, y1 + pad), max(0, x0 - pad):min(w, x1 + pad)]
        return self.kill_match.match(roi)

    def start(self):
        with self.thread_lock:
            if self.process_thread is None or not self.process_thread.is_alive():
                self.running = True
                self.process_thread = threading.Thread(target=self.process_frame, daemon=True)
                self.process_thread.start()

    def stop(self):
        with self.thread_lock:
            if self.process_thread:
                self.running = False
                self._frame_event.set()
                self.process_thread.join(timeout=1)
                if self.process_thread.is_alive():
                    print('监控线程未能在超时时间内停止')
                self.process_thread = None
                if self.sets['debug']:
                    cv2.destroyAllWindows()

    def __del__(self):
        self.running = False
        self._frame_event.set()
        if self.process_thread is not None:
            self.process_thread.join(timeout=1)
        cv2.destroyAllWindows()
