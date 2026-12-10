"""Wire the portable Mortal engine to mjai-reviewer's line protocol."""

import ctypes
import json
import os
import sys
import time
from pathlib import Path


def peak_working_set():
    # PROCESS_MEMORY_COUNTERS begins with cb, PageFaultCount, PeakWorkingSetSize.
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD),
                    ("peak", ctypes.c_size_t), ("remaining", ctypes.c_size_t * 7)]

    handle = ctypes.windll.kernel32.GetCurrentProcess
    handle.restype = wintypes.HANDLE
    counter = Counters()
    counter.cb = ctypes.sizeof(counter)
    return counter.peak if ctypes.windll.psapi.GetProcessMemoryInfo(
        wintypes.HANDLE(handle()), ctypes.byref(counter), counter.cb) else None


def load_torch_model():
    import torch

    sys.path.append(os.environ["RATING_MORTAL_SOURCE"])
    from model import Brain, DQN

    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False

    state = torch.load(os.environ["RATING_MORTAL_WEIGHTS"], weights_only=True, map_location="cpu")
    cfg = state["config"]
    version = cfg["control"]["version"]
    blocks = cfg["resnet"]["num_blocks"]
    channels = cfg["resnet"]["conv_channels"]
    if (version, blocks, channels) != (4, 40, 192):
        raise ValueError(f"Unexpected architecture: {(version, blocks, channels)}")
    brain = Brain(version=version, num_blocks=blocks, conv_channels=channels).eval()
    dqn = DQN(version=version).eval()
    brain.load_state_dict(state["mortal"], strict=True)
    dqn.load_state_dict(state["current_dqn"], strict=True)
    return torch, brain, dqn


def export_onnx(path):
    torch, brain, dqn = load_torch_model()

    class MortalNetwork(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.brain, self.dqn = brain, dqn

        def forward(self, obs, masks):
            return self.dqn(self.brain(obs), masks)

    torch.onnx.export(MortalNetwork().eval(), (torch.zeros(1, 1012, 34), torch.ones(1, 46, dtype=torch.bool)),
                      path, dynamo=False, opset_version=18, input_names=["observations", "masks"],
                      output_names=["q_values"], dynamic_axes={name: {0: "batch"}
                          for name in ("observations", "masks", "q_values")})


class DirectMLEngine:
    engine_type = "mortal"
    name = "mortal"
    version = 4
    is_oracle = False
    enable_quick_eval = False
    enable_rule_based_agari_guard = True

    def __init__(self, path, ort_profile):
        import numpy as np

        packages = os.environ.get("MAJSOUL_RATING_DIRECTML_PACKAGES")
        if packages:
            sys.path.insert(0, packages)
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.enable_mem_pattern = False
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.intra_op_num_threads = 2
        if ort_profile:
            options.enable_profiling = True
            options.profile_file_prefix = ort_profile
        providers = [("DmlExecutionProvider", {"device_filter": "gpu", "performance_preference": "high_performance"}),
                     "CPUExecutionProvider"]
        self.session = ort.InferenceSession(path, sess_options=options, providers=providers)
        if self.session.get_providers()[0] != "DmlExecutionProvider":
            raise RuntimeError("DirectML GPU provider failed to initialize")
        self.session.disable_fallback()
        self.ort_version = ort.__version__
        self.np = np

    def react_batch(self, obs, masks, _invisible_obs):
        legal = self.np.stack(masks)
        q, = self.session.run(None, {"observations": self.np.stack(obs), "masks": legal})
        return q.argmax(axis=1).tolist(), q.tolist(), legal.tolist(), [True] * len(q)


def main():
    from libriichi.mjai import Bot

    started = time.perf_counter()
    onnx = os.environ.get("RATING_MORTAL_ONNX")
    ort_profile = os.environ.get("RATING_MORTAL_ORT_PROFILE")
    torch = None
    device = None
    if onnx and os.environ.get("RATING_MORTAL_DEVICE") != "cpu":
        try:
            engine = DirectMLEngine(onnx, ort_profile)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            print(f"DirectML 初始化失败，改用 PyTorch。{error}", file=sys.stderr)
        else:
            device = "directml"
    if device is None:
        torch, brain, dqn = load_torch_model()
        from engine import MortalEngine

        use_cuda = os.environ.get("RATING_MORTAL_DEVICE") != "cpu" and torch.cuda.is_available()
        device = "cuda:0" if use_cuda else "cpu"
        engine = MortalEngine(brain, dqn, version=4, is_oracle=False, device=torch.device(device),
                              enable_amp=False, enable_quick_eval=False,
                              enable_rule_based_agari_guard=True, name="mortal")
    bot = Bot(engine, int(sys.argv[1]))
    setup_seconds = time.perf_counter() - started

    hands = 0
    for line in sys.stdin:
        event = json.loads(line)
        hands += event["type"] == "start_kyoku"
        reaction = bot.react(line)
        print(reaction or '{"type":"none","meta":{"mask_bits":0}}', flush=True)

    use_cuda = device == "cuda:0"
    if use_cuda:
        torch.cuda.synchronize()
    profile = {"device": device, "torch": torch.__version__ if torch else None,
               "cuda": torch.version.cuda if torch else None,
               "onnxruntime": engine.ort_version if device == "directml" else None,
               "gpu": torch.cuda.get_device_name(device) if use_cuda else None,
               "setup_seconds": setup_seconds, "elapsed_seconds": time.perf_counter() - started,
               "working_set_peak_bytes": peak_working_set(),
               "cuda_peak_allocated_bytes": torch.cuda.max_memory_allocated(device) if use_cuda else None,
               "cuda_peak_reserved_bytes": torch.cuda.max_memory_reserved(device) if use_cuda else None}
    if ort_profile and device == "directml":
        profile["ort_trace"] = engine.session.end_profiling()
    Path(os.environ["RATING_MORTAL_PROFILE"]).write_text(json.dumps(profile), encoding="utf-8")
    # The stock reviewer expects one matrix per hand even without a GRP model.
    # Its Rating uses action Q values only. The caller drops the protocol padding.
    print(json.dumps({"model_tag": os.environ["RATING_MORTAL_TAG"],
                      "phi_matrix": [[[0] * 4 for _ in range(4)] for _ in range(hands)]}), flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "--export-onnx":
        export_onnx(sys.argv[2])
    else:
        main()
