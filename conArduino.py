import serial
import time

PORT = "COM5"      # port de l'Arduino (Gestionnaire de peripheriques > Ports)
warned = False     # pour n'afficher l'avertissement qu'une seule fois


def conARD():
    global warned

    # Open the serial port and set the baudrate
    try:
        arduino = serial.Serial(port=PORT, baudrate=9600, timeout=1)
    except serial.SerialException as e:
        # Pas d'Arduino : on continue sans le buzzer au lieu d'arreter le programme
        if not warned:
            print(f"Arduino introuvable sur {PORT}, on continue sans buzzer ({e})")
            warned = True
        return None

    with arduino:
        # Wait for Arduino to initialize
        time.sleep(3)

        # Send a message to the Arduino
        arduino.write(b'Hello Arduino\n')

        # Read the response from the Arduino
        response = arduino.readline().decode('utf-8', errors='ignore').strip()

    print(f"Arduino says: {response}")
    return response
