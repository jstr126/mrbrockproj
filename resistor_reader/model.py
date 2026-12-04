"""The two networks (training side; the runtime uses the exported ONNX files).

PartNet looks at the rectified board view (downscaled to 256 px, 5 px/mm) and
says whether a resistor is there and where its body and leads are.
BandNet reads the straightened strip cut along the body and gives a colour
class for each of the 5 band slots, in reading order."""
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F
import torchvision

from .catalog import BAND_CLASSES, SLOTS
from .measure import PART_INPUT

MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)


class Decoder(nn.Module):
    """Small top-down pyramid over MobileNetV3-Small features (strides 2..32)."""
    def __init__(self, channels=(16, 16, 24, 48, 576), width=24, classes=3):
        super().__init__()
        self.lateral = nn.ModuleList(nn.Conv2d(c, width, 1) for c in channels)
        self.refine = nn.ModuleList(nn.Sequential(
            nn.Conv2d(width, width, 3, padding=1, groups=width), nn.ReLU(inplace=True),
            nn.Conv2d(width, width, 1), nn.ReLU(inplace=True)) for _ in channels)
        self.output = nn.Conv2d(width, classes, 1)

    def forward(self, features):
        h = self.refine[-1](self.lateral[-1](features[-1]))
        for i in range(len(features) - 2, -1, -1):
            h = self.refine[i](self.lateral[i](features[i]) +
                               F.interpolate(h, size=features[i].shape[-2:], mode="bilinear", align_corners=False))
        return self.output(h)


class PartNet(nn.Module):
    def __init__(self, pretrained=False):
        super().__init__()
        net = torchvision.models.mobilenet_v3_small(
            weights=torchvision.models.MobileNet_V3_Small_Weights.DEFAULT if pretrained else None)
        self.features, self.pool = net.features, net.avgpool
        self.head = nn.Sequential(nn.Linear(576, 128), nn.ReLU(inplace=True), nn.Dropout(0.2), nn.Linear(128, 2))
        self.decoder = Decoder()

    def forward(self, x):
        """x: (B, 3, 256, 256) RGB in [0, 1] -> (resistor logits (B, 2), mask logits (B, 3, 128, 128))."""
        x = (x - MEAN.to(x.device)) / STD.to(x.device)
        feats = []
        for i, block in enumerate(self.features):
            x = block(x)
            if i in (0, 1, 3, 8, 12):
                feats.append(x)
        return self.head(self.pool(x).flatten(1)), self.decoder(feats)


def _conv(cin, cout, stride):
    return nn.Sequential(nn.Conv2d(cin, cout, 3, stride, 1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True))


class BandNet(nn.Module):
    """Keeps position along the strip (no global pooling over length), so the
    band order and the wider gap before the tolerance band stay visible."""
    def __init__(self):
        super().__init__()
        self.conv = nn.Sequential(_conv(3, 32, 1), _conv(32, 32, (2, 1)), _conv(32, 64, (2, 2)),
                                  _conv(64, 64, (2, 1)), _conv(64, 96, (2, 2)))      # -> (96, 2, 32)
        self.seq = nn.Sequential(nn.Conv1d(96, 96, 5, padding=2), nn.BatchNorm1d(96), nn.ReLU(inplace=True))
        self.head = nn.Sequential(nn.Flatten(), nn.Dropout(0.2), nn.Linear(96 * 32, 256), nn.ReLU(inplace=True),
                                  nn.Linear(256, SLOTS * len(BAND_CLASSES)))

    def forward(self, x):
        """x: (B, 3, 32, 128) RGB strip divided by board white -> (B, SLOTS, classes) logits."""
        h = self.conv((x - 0.5) / 0.25).mean(2)
        return self.head(self.seq(h)).view(-1, SLOTS, len(BAND_CLASSES))


def save(model, path, extra=None):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    torch.save({"state_dict": model.state_dict(), **(extra or {})}, tmp)
    tmp.replace(path)


def load(cls, path, device="cpu"):
    ckpt = torch.load(path, map_location=device, weights_only=False)
    model = cls()
    model.load_state_dict(ckpt["state_dict"])
    return model.to(device).eval(), ckpt
