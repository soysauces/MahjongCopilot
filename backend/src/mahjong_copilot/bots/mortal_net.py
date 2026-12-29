"""Mortal network definitions and inference engine (shared by the 4P and 3P models).

The architecture matches the upstream Mortal model definition (state_dict keys are unchanged),
so checkpoints trained with Mortal load as-is. Shape constants (``obs_shape``/``ACTION_SPACE``)
come from the engine module (``riichi`` for 4P, ``libriichi3p`` for 3P).
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

import torch
from torch import Tensor, nn
from torch.distributions import Categorical, Normal


class ChannelAttention(nn.Module):
    def __init__(self, channels: int, ratio: int = 16, actv_builder=nn.ReLU, bias: bool = True) -> None:
        super().__init__()
        self.shared_mlp = nn.Sequential(
            nn.Linear(channels, channels // ratio, bias=bias),
            actv_builder(),
            nn.Linear(channels // ratio, channels, bias=bias),
        )
        if bias:
            for mod in self.modules():
                if isinstance(mod, nn.Linear):
                    nn.init.constant_(mod.bias, 0)

    def forward(self, x: Tensor) -> Tensor:
        avg_out = self.shared_mlp(x.mean(-1))
        max_out = self.shared_mlp(x.amax(-1))
        weight = (avg_out + max_out).sigmoid()
        return weight.unsqueeze(-1) * x


class ResBlock(nn.Module):
    def __init__(
        self,
        channels: int,
        *,
        norm_builder=nn.Identity,
        actv_builder=nn.ReLU,
        pre_actv: bool = False,
    ) -> None:
        super().__init__()
        self.pre_actv = pre_actv
        if pre_actv:
            self.res_unit = nn.Sequential(
                norm_builder(),
                actv_builder(),
                nn.Conv1d(channels, channels, kernel_size=3, padding=1, bias=False),
                norm_builder(),
                actv_builder(),
                nn.Conv1d(channels, channels, kernel_size=3, padding=1, bias=False),
            )
        else:
            self.res_unit = nn.Sequential(
                nn.Conv1d(channels, channels, kernel_size=3, padding=1, bias=False),
                norm_builder(),
                actv_builder(),
                nn.Conv1d(channels, channels, kernel_size=3, padding=1, bias=False),
                norm_builder(),
            )
            self.actv = actv_builder()
        self.ca = ChannelAttention(channels, actv_builder=actv_builder, bias=True)

    def forward(self, x: Tensor) -> Tensor:
        out = self.res_unit(x)
        out = self.ca(out)
        out = out + x
        if not self.pre_actv:
            out = self.actv(out)
        return out


class ResNet(nn.Module):
    def __init__(
        self,
        in_channels: int,
        conv_channels: int,
        num_blocks: int,
        *,
        norm_builder=nn.Identity,
        actv_builder=nn.ReLU,
        pre_actv: bool = False,
    ) -> None:
        super().__init__()
        blocks = [
            ResBlock(
                conv_channels,
                norm_builder=norm_builder,
                actv_builder=actv_builder,
                pre_actv=pre_actv,
            )
            for _ in range(num_blocks)
        ]
        layers: list[nn.Module] = [nn.Conv1d(in_channels, conv_channels, kernel_size=3, padding=1, bias=False)]
        if pre_actv:
            layers += [*blocks, norm_builder(), actv_builder()]
        else:
            layers += [norm_builder(), actv_builder(), *blocks]
        layers += [
            nn.Conv1d(conv_channels, 32, kernel_size=3, padding=1),
            actv_builder(),
            nn.Flatten(),
            nn.Linear(32 * 34, 1024),
        ]
        self.net = nn.Sequential(*layers)

    def forward(self, x: Tensor) -> Tensor:
        return self.net(x)


class Brain(nn.Module):
    def __init__(self, *, conv_channels: int, num_blocks: int, consts, is_oracle: bool = False, version: int = 1):
        super().__init__()
        self.is_oracle = is_oracle
        self.version = version
        self._consts = consts

        in_channels = consts.obs_shape(version)[0]
        if is_oracle:
            in_channels += consts.oracle_obs_shape(version)[0]

        norm_builder = partial(nn.BatchNorm1d, conv_channels, momentum=0.01)
        actv_builder: Callable[..., nn.Module] = partial(nn.Mish, inplace=True)
        pre_actv = True

        match version:
            case 1:
                actv_builder = partial(nn.ReLU, inplace=True)
                pre_actv = False
                self.latent_net = nn.Sequential(
                    nn.Linear(1024, 512),
                    nn.ReLU(inplace=True),
                )
                self.mu_head = nn.Linear(512, 512)
                self.logsig_head = nn.Linear(512, 512)
            case 2:
                pass
            case 3 | 4:
                norm_builder = partial(nn.BatchNorm1d, conv_channels, momentum=0.01, eps=1e-3)
            case _:
                raise ValueError(f"Unexpected version {self.version}")

        self.encoder = ResNet(
            in_channels=in_channels,
            conv_channels=conv_channels,
            num_blocks=num_blocks,
            norm_builder=norm_builder,
            actv_builder=actv_builder,
            pre_actv=pre_actv,
        )
        self.actv = actv_builder()
        # always use EMA or CMA when True
        self._freeze_bn = False

    def forward(self, obs: Tensor, invisible_obs: Tensor | None = None) -> Tensor | tuple[Tensor, Tensor]:
        if self.is_oracle:
            assert invisible_obs is not None
            obs = torch.cat((obs, invisible_obs), dim=1)
        phi = self.encoder(obs)
        match self.version:
            case 1:
                latent_out = self.latent_net(phi)
                return self.mu_head(latent_out), self.logsig_head(latent_out)
            case 2 | 3 | 4:
                return self.actv(phi)
            case _:
                raise ValueError(f"Unexpected version {self.version}")

    def train(self, mode: bool = True):  # type: ignore[override]
        super().train(mode)
        if self._freeze_bn:
            for mod in self.modules():
                if isinstance(mod, nn.BatchNorm1d):
                    mod.eval()
        return self

    def reset_running_stats(self) -> None:
        for mod in self.modules():
            if isinstance(mod, nn.BatchNorm1d):
                mod.reset_running_stats()

    def freeze_bn(self, value: bool):
        self._freeze_bn = value
        return self.train(self.training)


class DQN(nn.Module):
    def __init__(self, *, consts, version: int = 1) -> None:
        super().__init__()
        self.version = version
        self._consts = consts
        action_space = consts.ACTION_SPACE
        self.v_head: nn.Module
        self.a_head: nn.Module
        match version:
            case 1:
                self.v_head = nn.Linear(512, 1)
                self.a_head = nn.Linear(512, action_space)
            case 2 | 3:
                hidden_size = 512 if version == 2 else 256
                self.v_head = nn.Sequential(
                    nn.Linear(1024, hidden_size),
                    nn.Mish(inplace=True),
                    nn.Linear(hidden_size, 1),
                )
                self.a_head = nn.Sequential(
                    nn.Linear(1024, hidden_size),
                    nn.Mish(inplace=True),
                    nn.Linear(hidden_size, action_space),
                )
            case 4:
                self.net = nn.Linear(1024, 1 + action_space)
                nn.init.constant_(self.net.bias, 0)
            case _:
                raise ValueError(f"Unexpected version {self.version}")

    def forward(self, phi: Tensor, mask: Tensor) -> Tensor:
        if self.version == 4:
            v, a = self.net(phi).split((1, self._consts.ACTION_SPACE), dim=-1)
        else:
            v = self.v_head(phi)
            a = self.a_head(phi)
        a_sum = a.masked_fill(~mask, 0.0).sum(-1, keepdim=True)
        mask_sum = mask.sum(-1, keepdim=True)
        a_mean = a_sum / mask_sum
        return (v + a - a_mean).masked_fill(~mask, -torch.inf)


class MortalEngine:
    """Inference engine matching the ``riichi.mjai.Bot`` engine interface."""

    def __init__(
        self,
        brain: Brain,
        dqn: DQN,
        is_oracle: bool,
        version: int,
        device: torch.device | None = None,
        stochastic_latent: bool = False,
        enable_amp: bool = False,
        enable_quick_eval: bool = True,
        enable_rule_based_agari_guard: bool = False,
        name: str = "NoName",
        boltzmann_epsilon: float = 0,
        boltzmann_temp: float = 1,
        top_p: float = 1,
    ) -> None:
        self.engine_type = "mortal"
        self.device = device or torch.device("cpu")
        assert isinstance(self.device, torch.device)
        self.brain = brain.to(self.device).eval()
        self.dqn = dqn.to(self.device).eval()
        self.is_oracle = is_oracle
        self.version = version
        self.stochastic_latent = stochastic_latent

        self.enable_amp = enable_amp
        self.enable_quick_eval = enable_quick_eval
        self.enable_rule_based_agari_guard = enable_rule_based_agari_guard
        self.name = name

        self.boltzmann_epsilon = boltzmann_epsilon
        self.boltzmann_temp = boltzmann_temp
        self.top_p = top_p

    def react_batch(self, obs, masks, invisible_obs):
        with torch.autocast(self.device.type, enabled=self.enable_amp), torch.no_grad():
            return self._react_batch(obs, masks, invisible_obs)

    def _react_batch(self, obs, masks, invisible_obs):
        obs_t = torch.as_tensor(_stack(obs), device=self.device)
        masks_t = torch.as_tensor(_stack(masks), device=self.device)
        invisible_t = None
        if self.is_oracle:
            invisible_t = torch.as_tensor(_stack(invisible_obs), device=self.device)
        batch_size = obs_t.shape[0]

        if self.version == 1:
            mu, logsig = self.brain(obs_t, invisible_t)
            latent = Normal(mu, logsig.exp() + 1e-6).sample() if self.stochastic_latent else mu
            q_out = self.dqn(latent, masks_t)
        else:
            phi = self.brain(obs_t)
            q_out = self.dqn(phi, masks_t)

        if self.boltzmann_epsilon > 0:
            is_greedy = (
                torch.full((batch_size,), 1 - self.boltzmann_epsilon, device=self.device)
                .bernoulli()
                .to(torch.bool)
            )
            logits = (q_out / self.boltzmann_temp).masked_fill(~masks_t, -torch.inf)
            sampled = sample_top_p(logits, self.top_p)
            actions = torch.where(is_greedy, q_out.argmax(-1), sampled)
        else:
            is_greedy = torch.ones(batch_size, dtype=torch.bool, device=self.device)
            actions = q_out.argmax(-1)

        # The riichi engine expects Python lists (not numpy arrays) for all four return values.
        return actions.tolist(), q_out.tolist(), masks_t.tolist(), is_greedy.tolist()


def _stack(items):
    """Stack engine inputs, which may be numpy arrays or nested lists."""
    import numpy as np

    return np.stack([np.asarray(item) for item in items], axis=0)


def sample_top_p(logits: Tensor, p: float) -> Tensor:
    if p >= 1:
        return Categorical(logits=logits).sample()
    if p <= 0:
        return logits.argmax(-1)
    probs = logits.softmax(-1)
    probs_sort, probs_idx = probs.sort(-1, descending=True)
    probs_sum = probs_sort.cumsum(-1)
    mask = probs_sum - probs_sort > p
    probs_sort[mask] = 0.0
    return probs_idx.gather(-1, probs_sort.multinomial(1)).squeeze(-1)


def load_mortal_engine(model_file: str, consts) -> MortalEngine:
    """Load a Mortal checkpoint and build an inference engine for the given engine module."""
    device = torch.device("cuda") if torch.cuda.is_available() else torch.device("cpu")
    state = torch.load(model_file, map_location=device, weights_only=False)
    config = state["config"]
    version = config["control"]["version"]
    brain = Brain(
        version=version,
        conv_channels=config["resnet"]["conv_channels"],
        num_blocks=config["resnet"]["num_blocks"],
        consts=consts,
    ).eval()
    dqn = DQN(version=version, consts=consts).eval()
    brain.load_state_dict(state["mortal"])
    dqn.load_state_dict(state["current_dqn"])
    return MortalEngine(
        brain,
        dqn,
        is_oracle=False,
        device=device,
        enable_amp=False,
        enable_quick_eval=False,
        enable_rule_based_agari_guard=False,
        name="mortal",
        version=version,
    )
