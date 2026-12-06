"""Command line entry point."""
import argparse
import sys

from . import __version__, config as cfgmod
from .hid_backend import enumerate_devices
from .protocol import read_battery


def build_parser():
    parser = argparse.ArgumentParser(
        prog="gwolves-battery",
        description="Battery overlay for wireless mice compatible with the "
                    "mouse.xyz web driver.")
    parser.add_argument("--version", action="version",
                        version="%(prog)s " + __version__)
    parser.add_argument("--config", metavar="PATH",
                        help="use an alternate configuration file")
    parser.add_argument("--no-save", action="store_true",
                        help="never write settings (position, style...) to disk")

    actions = parser.add_argument_group("actions")
    actions.add_argument("--once", action="store_true",
                         help="print the battery level once and exit")
    actions.add_argument("--watch", action="store_true",
                         help="print continuously to the console, no overlay")
    actions.add_argument("--list-devices", action="store_true",
                         help="list HID interfaces to find your VID/PID")
    actions.add_argument("--dump-config", action="store_true",
                         help="print the effective configuration as JSON")
    actions.add_argument("--raw", action="store_true",
                         help="print the raw response frame once, for diagnostics")
    actions.add_argument("--watch-raw", type=int, metavar="SECONDS",
                         nargs="?", const=120,
                         help="sample raw frames and report which bytes change "
                              "(default 120s); plug or unplug the cable while "
                              "it runs to locate the charging byte")

    device = parser.add_argument_group("device")
    device.add_argument("--vid", metavar="ID", help="vendor ID, e.g. 0x33E4")
    device.add_argument("--pid", metavar="ID",
                        help="product ID; comma-separated to try several, "
                             "e.g. 0x3517,0x3508 for dongle then wired")
    device.add_argument("--device-id", type=int, metavar="N",
                        help="protocol deviceID byte (default 2)")
    device.add_argument("--feature-length", type=int, metavar="N",
                        help="feature report length, report ID included")

    ui = parser.add_argument_group("display")
    ui.add_argument("--mode", choices=("window", "tray"),
                    help="window: the floating widget; tray: a real "
                         "notification-area icon beside the clock")
    ui.add_argument("--style", choices=("pill", "ring", "minimal"))
    ui.add_argument("--font-size", type=int, metavar="N")
    ui.add_argument("--font-family", metavar="NAME")
    ui.add_argument("--opacity", type=float, metavar="F", help="0.1 to 1.0")
    ui.add_argument("--position", metavar="X,Y",
                    help="exact position, e.g. 40,40; releases any anchor")
    ui.add_argument("--anchor",
                    choices=("custom", "top-left", "top-right", "bottom-left",
                             "bottom-right", "tray"),
                    help="pin to a screen corner, or to 'tray' which sits on "
                         "the taskbar just left of the clock")
    ui.add_argument("--margin", metavar="X,Y",
                    help="offset from the anchor, e.g. 12,0")
    ui.add_argument("--interval", type=int, metavar="SECONDS",
                    help="polling interval (default 120)")
    return parser


def apply_overrides(cfg, args):
    device, overlay, polling = cfg["device"], cfg["overlay"], cfg["polling"]
    if args.vid:
        device["vendor_id"] = args.vid
    if args.pid:
        parts = [p.strip() for p in args.pid.split(",") if p.strip()]
        device["product_id"] = parts if len(parts) > 1 else parts[0]
    if args.device_id is not None:
        device["device_id"] = args.device_id
    if args.feature_length is not None:
        device["feature_report_length"] = args.feature_length
    if args.mode:
        overlay["mode"] = args.mode
    if args.style:
        overlay["style"] = args.style
    if args.font_size is not None:
        overlay["font_size"] = args.font_size
    if args.font_family:
        overlay["font_family"] = args.font_family
    if args.opacity is not None:
        overlay["opacity"] = args.opacity
    if args.anchor:
        overlay["anchor"] = args.anchor
    if args.position:
        try:
            x, y = (int(v) for v in args.position.split(",", 1))
            overlay["x"], overlay["y"] = x, y
        except ValueError:
            raise SystemExit("--position expects X,Y (e.g. 40,40)")
        if not args.anchor:
            overlay["anchor"] = "custom"
    if args.margin:
        try:
            mx, my = (int(v) for v in args.margin.split(",", 1))
            overlay["margin_x"], overlay["margin_y"] = mx, my
        except ValueError:
            raise SystemExit("--margin expects X,Y (e.g. 12,0)")
    if args.interval is not None:
        polling["interval_seconds"] = args.interval
    return cfg


def cmd_list_devices():
    from .protocol import COMPX_REPORT_LENGTH

    devices = enumerate_devices()
    if not devices:
        print("No HID interface detected.")
        return 1
    print("%-9s %-9s %-11s %-5s %-5s %-8s %s" %
          ("VID", "PID", "USAGE", "IN", "OUT", "FEATURE", "PRODUCT"))
    print("-" * 88)
    for info in sorted(devices, key=lambda i: (i.vendor_id, i.product_id)):
        marker = ""
        if (info.feature_length or 0) >= 65:
            marker = "  <-- feature"
        elif (info.input_length == COMPX_REPORT_LENGTH
              and info.output_length == COMPX_REPORT_LENGTH
              and (info.usage_page or 0) >= 0xFF00):
            marker = "  <-- compx"
        print("0x%04X    0x%04X    %04X:%04X   %-5d %-5d %-8d %s%s" %
              (info.vendor_id, info.product_id, info.usage_page, info.usage,
               info.input_length or 0, info.output_length or 0,
               info.feature_length or 0, (info.product or "")[:26], marker))
    print("\nMarked rows are the vendor interface a protocol runs on:")
    print("  feature  65+ byte feature report  (Fenrir/Lycan Asym and kin)")
    print("  compx    17-byte in and out       (Receiver RS and kin)")
    return 0


def cmd_once(cfg):
    status = read_battery(cfg)
    if status is None:
        print("Mouse not found or powered off.", file=sys.stderr)
        return 1
    extra = "  (charging)" if status.charging else ""
    if status.voltage_mv:
        extra += "  %.3f V" % (status.voltage_mv / 1000.0)
    print("Battery: %d%%%s" % (status.percent, extra))
    return 0


def _hex(frame, count=12):
    return " ".join("%02X" % b for b in frame[:count])


def cmd_raw(cfg):
    from .protocol import find_device, read_raw
    info, protocol = find_device(cfg)
    if info is None:
        print("Mouse not found or powered off.", file=sys.stderr)
        return 1
    frame = read_raw(cfg, info, protocol)
    if frame is None:
        print("Device found but it did not answer.", file=sys.stderr)
        return 1

    print("device  : 0x%04X:0x%04X  %s" % (info.vendor_id, info.product_id,
                                           info.product or ""))
    print("protocol: %s   (usage %04X:%04X)"
          % (protocol, info.usage_page, info.usage))
    print("raw     : %s" % _hex(frame, 16))
    print("index   :  0  1  2  3  4  5  6  7  8  9 10 11 12 13 14 15")
    print()
    if protocol == "compx":
        print("echo     raw[1] = 0x%02X" % frame[1])
        print("raw[6]          = %d   (battery percentage)" % frame[6])
        print("raw[7]          = %d   (%s)"
              % (frame[7], "charging" if frame[7] else "on battery"))
        print("raw[8..9]       = %d mV (battery voltage)"
              % ((frame[8] << 8) | frame[9]))
    else:
        print("header   raw[1] = 0x%02X" % frame[1])
        print("echo     raw[6] = 0x%02X" % frame[6])
        print("raw[7]          = %d   (%s)"
              % (frame[7], "charging" if frame[7] else "on battery"))
        print("raw[8]          = %d   (battery percentage)" % frame[8])
    return 0


def cmd_watch_raw(cfg, duration):
    import time
    from .protocol import read_raw

    interval = 3
    print("Sampling for %ds every %ds. Plug or unplug the cable while it runs."
          % (duration, interval))
    print("A conclusive test needs the battery below ~95%: at full charge the\n"
          "charging circuit stops, so a charging flag would read 0 anyway.\n")

    samples = []
    start = time.time()
    try:
        while time.time() - start < duration:
            frame = read_raw(cfg)
            stamp = time.strftime("%H:%M:%S")
            if frame is None:
                print("%s  no response (mouse asleep?)" % stamp)
            else:
                print("%s  %s" % (stamp, _hex(frame, 16)))
                samples.append(bytes(frame[:16]))
            time.sleep(interval)
    except KeyboardInterrupt:
        pass

    print()
    if len(samples) < 2:
        print("Not enough valid samples to compare.")
        return 1
    changed = [(i, sorted({s[i] for s in samples})) for i in range(16)]
    changed = [(i, v) for i, v in changed if len(v) > 1]
    if not changed:
        print("No byte changed across %d samples." % len(samples))
        return 0
    print("Bytes that changed:")
    for i, values in changed:
        print("   raw[%d] : %s" % (i, " -> ".join(str(v) for v in values)))
    return 0


def cmd_watch(cfg):
    import time
    interval = max(5, int(cfg["polling"]["interval_seconds"]))
    print("Polling every %ds. Press Ctrl+C to stop." % interval)
    try:
        while True:
            status = read_battery(cfg)
            stamp = time.strftime("%H:%M:%S")
            if status is None:
                print("%s  --  (unavailable)" % stamp)
            else:
                extra = "  charging" if status.charging else ""
                if status.voltage_mv:
                    extra += "  %.3f V" % (status.voltage_mv / 1000.0)
                print("%s  %3d%%%s" % (stamp, status.percent, extra))
            time.sleep(interval)
    except KeyboardInterrupt:
        return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.list_devices:
        return cmd_list_devices()

    try:
        cfg, path = cfgmod.load(args.config)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    cfg = apply_overrides(cfg, args)

    if args.dump_config:
        import json
        print("# effective configuration (file: %s)" % path)
        print(json.dumps(cfg, indent=2, ensure_ascii=False))
        return 0
    if args.raw:
        return cmd_raw(cfg)
    if args.watch_raw is not None:
        return cmd_watch_raw(cfg, args.watch_raw)
    if args.once:
        return cmd_once(cfg)
    if args.watch:
        return cmd_watch(cfg)

    from .overlay import Overlay
    Overlay(cfg, False if args.no_save else path).run()
    return 0
