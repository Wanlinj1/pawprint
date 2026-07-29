import asyncio
import logging
from pawprint import PawPrintController, Color

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(name)s: %(message)s')

async def on_button_change(controller: PawPrintController, is_pressed: bool):
    """Вызывается только при реальном изменении состояния кнопки"""
    if is_pressed:
        print("🔴 Кнопка нажата!")
        # Меняем центр на красный, боковые мигают красным/желтым быстро
        await controller.set_button_visuals(
            main_color=Color.RED,
            shoulder_color1=Color.RED,
            shoulder_color2=Color.YELLOW,
            blink_speed=2
        )
    else:
        print("🔵 Кнопка отпущена!")
        # Меняем центр на синий, боковые медленно мигают синим/бирюзовым
        await controller.set_button_visuals(
            main_color=Color.BLUE,
            shoulder_color1=Color.BLUE,
            shoulder_color2=Color.CYAN,
            blink_speed=1
        )

async def on_connected(controller: PawPrintController):
    print("🎉 Пульт подключен!")
    # Задаем стартовый вид (синий центр, боковые мигают)
    await controller.set_button_visuals(
        main_color=Color.BLUE,
        shoulder_color1=Color.BLUE,
        shoulder_color2=Color.CYAN,
        blink_speed=1
    )

async def main():
    controller = PawPrintController(name="47L120300")
    
    controller.on_connected = on_connected
    controller.on_button_change = on_button_change

    try:
        await controller.connect()
        while controller.is_connected:
            await asyncio.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        if controller.is_connected:
            await controller.disconnect()

if __name__ == "__main__":
    asyncio.run(main())