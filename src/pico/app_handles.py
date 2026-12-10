"""The composed app's handles, kept apart from ``app.py``, which is unloaded after boot: an instance keeps the module
that defines its class alive."""

from displays.manager import DisplayManager
from services.button_dispatcher import ButtonDispatcher
from services.network_service import NetworkService
from services.network_upkeep import NetworkUpkeep
from services.tick_scheduler import TickScheduler


class App:
    """Handles to the long-lived objects of the composed app."""

    def __init__(
        self,
        display_manager: DisplayManager,
        tick_scheduler: TickScheduler,
        button_dispatcher: ButtonDispatcher,
        network_service: NetworkService,
        network_upkeep: NetworkUpkeep,
    ) -> None:
        self.display_manager = display_manager
        self.tick_scheduler = tick_scheduler
        self.button_dispatcher = button_dispatcher
        self.network_service = network_service
        self.network_upkeep = network_upkeep
