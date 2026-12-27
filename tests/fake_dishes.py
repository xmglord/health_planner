"""The model that looks at plates and menus, played by fixed answers."""

from health_planner.service.eating_out import MenuAnswer, MenuDish, PlateAnswer, Seen
from health_planner.service.model_calls import Usage

USAGE = Usage("claude-haiku-5-5", 9000, 300)


def seen(dish: str, count: int = 1, size: str = "normal") -> Seen:
    return Seen.model_validate({"dish": dish, "count": count, "size": size})


class FixedDishes:
    """Sees the same plate and the same menu in every photo."""

    def __init__(self) -> None:
        self.languages: list[str] = []
        self.on_plate: PlateAnswer | None = PlateAnswer(
            is_food=True,
            dishes=[seen("taco_pork", 3), seen("guacamole", size="small"), seen("beer")],
            unknown=["white sauce, on the side"],
        )
        self.on_menu: MenuAnswer | None = MenuAnswer(
            is_menu=True,
            dishes=[
                MenuDish(
                    name="Grilled chicken with salad",
                    price=165,
                    kcal=None,
                    made_of=[seen("chicken_grilled"), seen("salad_dressing")],
                ),
                MenuDish(
                    name="Burger with fries",
                    price=189,
                    kcal=1050,
                    made_of=[seen("cheeseburger"), seen("fries")],
                ),
                MenuDish(name="Pozole", price=130, kcal=None, made_of=[seen("pozole")]),
                MenuDish(name="House special", price=210, kcal=None, made_of=[]),
            ],
        )

    def plate(self, image: bytes, language: str) -> tuple[PlateAnswer | None, Usage]:
        self.languages.append(language)
        return self.on_plate, USAGE

    def menu(self, image: bytes, language: str) -> tuple[MenuAnswer | None, Usage]:
        self.languages.append(language)
        return self.on_menu, USAGE
