
import yaml


class RoomPhysics:
    """
    Single-zone lumped RC thermal model.

    Electrical power: W
    Thermal cooling capacity: W_th
    Thermal capacity: J/K
    Thermal conductance UA: W/K
    """

    def __init__(self, config):
        self.config = config

        # Initial zone conditions
        self.temperature = float(config["initial_temperature"])
        self.area = float(config["area_m2"])

        # Thermal parameters
        thermal = config["thermal"]

        self.thermal_capacity = float(
            thermal["thermal_capacity_j_per_k"]
        )

        self.ua = float(thermal["ua_w_per_k"])

        if self.thermal_capacity <= 0 or self.ua <= 0:
            raise ValueError("Thermal parameters must be positive")

        # HVAC parameters
        hvac = config["hvac"]

        self.rated_hvac_power_w = (
            float(hvac["rated_power_kw"]) * 1000.0
        )

        self.nominal_cop = float(hvac["cop_nominal"])

        self.cooling_capacity_w = (
            float(hvac["cooling_capacity_kw"]) * 1000.0
        )

        if self.nominal_cop <= 0:
            raise ValueError("COP must be positive")

        expected_cooling = (
            self.rated_hvac_power_w * self.nominal_cop
        )

        if abs(self.cooling_capacity_w - expected_cooling) > 1.0:
            raise ValueError(
                "Cooling capacity is inconsistent with rated power and COP"
            )

        # Lighting parameters
        lighting = config["lighting"]

        self.rated_light_power_w = (
            float(lighting["rated_power_kw"]) * 1000.0
        )

        # Fraction of lighting electrical power converted to
        # sensible heat inside the zone.
        # Default 0.0 preserves the previous thermal model.
        self.lighting_heat_fraction = float(
            lighting.get("heat_fraction", 0.0)
        )

        if not 0.0 <= self.lighting_heat_fraction <= 1.0:
            raise ValueError(
                "lighting heat_fraction must be between 0 and 1"
            )

        # Current electrical power
        self.hvac_power = 0.0
        self.light_power = 0.0

        # Thermal diagnostics
        self.last_heat_gain_w = 0.0
        self.last_occupancy_heat_w = 0.0
        self.last_lighting_heat_w = 0.0
        self.last_cooling_w = 0.0

    def calculate_hvac_performance(
        self,
        requested_cooling_fraction,
        cop_factor=1.0,
    ):
        """
        Calculate actual HVAC electrical and cooling performance.

        requested_cooling_fraction:
            Requested thermal cooling / nominal cooling capacity.

        cop_factor:
            1.0 = nominal COP.
            0.6 = COP reduced to 60% of nominal (F4).

        Returns:
            electrical_fraction,
            actual_cooling_fraction,
            actual_cop
        """

        if not 0.0 <= requested_cooling_fraction <= 1.0:
            raise ValueError(
                "requested_cooling_fraction must be between 0 and 1"
            )

        if not 0.0 < cop_factor <= 1.0:
            raise ValueError("cop_factor must be in (0, 1]")

        if requested_cooling_fraction == 0.0:
            return 0.0, 0.0, self.nominal_cop * cop_factor

        actual_cop = self.nominal_cop * cop_factor

        # Requested thermal cooling in watts
        requested_cooling_w = (
            self.cooling_capacity_w * requested_cooling_fraction
        )

        # Electrical power required at the degraded COP
        required_electrical_w = (
            requested_cooling_w / actual_cop
        )

        # Respect the rated electrical power limit
        actual_electrical_w = min(
            required_electrical_w,
            self.rated_hvac_power_w
        )

        # Actual thermal cooling delivered
        actual_cooling_w = actual_electrical_w * actual_cop

        electrical_fraction = (
            actual_electrical_w / self.rated_hvac_power_w
        )

        actual_cooling_fraction = (
            actual_cooling_w / self.cooling_capacity_w
        )

        return (
            electrical_fraction,
            actual_cooling_fraction,
            actual_cop
        )

    def update_temperature(
        self,
        outdoor_temperature,
        occupancy,
        hvac_on,
        dt_seconds=300,
        cooling_fraction=1.0,
        cooling_capacity_factor=1.0,
        light_on=False,
    ):
        """
        Update indoor temperature using the RC thermal model.
        """

        if dt_seconds <= 0:
            raise ValueError("dt_seconds must be positive")

        if occupancy < 0:
            raise ValueError("occupancy cannot be negative")

        if not 0.0 <= cooling_fraction <= 1.0:
            raise ValueError(
                "cooling_fraction must be between 0 and 1"
            )

        if not 0.0 <= cooling_capacity_factor <= 1.0:
            raise ValueError(
                "cooling_capacity_factor must be between 0 and 1"
            )

        # Heat transfer through building envelope
        heat_gain = (
            self.ua *
            (float(outdoor_temperature) - self.temperature)
        )

        # Occupancy sensible heat
        occupancy_heat = float(occupancy) * 100.0

        # Lighting sensible heat
        lighting_heat = (
            self.rated_light_power_w * self.lighting_heat_fraction
            if light_on else 0.0
        )

        # Actual delivered cooling
        cooling = 0.0

        if hvac_on:
            cooling = (
                self.cooling_capacity_w
                * cooling_fraction
                * cooling_capacity_factor
            )

        # Thermal energy balance
        net_heat = (
            heat_gain
            + occupancy_heat
            + lighting_heat
            - cooling
        )

        temperature_change = (
            net_heat * float(dt_seconds)
            / self.thermal_capacity
        )

        self.temperature += temperature_change

        # Diagnostics
        self.last_heat_gain_w = heat_gain
        self.last_occupancy_heat_w = occupancy_heat
        self.last_lighting_heat_w = lighting_heat
        self.last_cooling_w = cooling

        return self.temperature

    def calculate_hvac_fraction(
        self,
        setpoint,
        modulation_band_c=2.0,
        enabled=True,
    ):
        """
        Calculate proportional HVAC cooling demand.
        """

        if modulation_band_c <= 0:
            raise ValueError("modulation_band_c must be positive")

        if not enabled or self.temperature <= setpoint:
            return 0.0

        fraction = (
            (self.temperature - setpoint)
            / modulation_band_c
        )

        return max(0.0, min(1.0, fraction))

    def calculate_power(
        self,
        hvac_on,
        light_on,
        hvac_fraction=1.0,
    ):
        """
        Calculate electrical power consumption.
        """

        if not 0.0 <= hvac_fraction <= 1.0:
            raise ValueError(
                "hvac_fraction must be between 0 and 1"
            )

        self.hvac_power = (
            self.rated_hvac_power_w * hvac_fraction
            if hvac_on else 0.0
        )

        self.light_power = (
            self.rated_light_power_w
            if light_on else 0.0
        )

        return self.hvac_power + self.light_power


if __name__ == "__main__":

    with open("building_config.yaml", "r") as file:
        config = yaml.safe_load(file)

    print("HVAC PERFORMANCE MODEL TEST")
    print("=" * 65)

    for room_config in config["rooms"]:

        model = RoomPhysics(room_config)

        print(f"\nZone: {room_config['id']}")

        for cop_factor, label in [
            (1.0, "NORMAL"),
            (0.6, "F4 - LOW COP"),
        ]:

            electrical_fraction, cooling_fraction, actual_cop = (
                model.calculate_hvac_performance(
                    requested_cooling_fraction=1.0,
                    cop_factor=cop_factor,
                )
            )

            electrical_power = (
                model.rated_hvac_power_w * electrical_fraction
            )

            cooling_power = (
                model.cooling_capacity_w * cooling_fraction
            )

            print(f"\n{label}")
            print(f"COP: {actual_cop:.2f}")
            print(
                f"Electrical power: "
                f"{electrical_power / 1000:.2f} kW"
            )
            print(
                f"Cooling power: "
                f"{cooling_power / 1000:.2f} kW"
            )
            print(
                f"Electrical fraction: "
                f"{electrical_fraction:.4f}"
            )
            print(
                f"Cooling fraction: "
                f"{cooling_fraction:.4f}"
            )

    print("\nHVAC PERFORMANCE TEST: COMPLETED")

