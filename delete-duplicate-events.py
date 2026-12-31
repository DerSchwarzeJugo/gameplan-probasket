# Removes duplicate events from the club calendar and keeps one event per game.
# Lists the duplicates first and only deletes them after confirmation.
from config import CLUBNAME, GAMEDBPATH
from script import getGoogleService, loadCalendar, updateGameDB, setupLogging
from googleapiclient.errors import HttpError
import sqlite3
import logging

DESCRIPTIONPREFIX = 'SpielNr. '
RETRIES = 5


def main():
    setupLogging()
    service = getGoogleService()
    calendarId = loadCalendar('isClubCalendar', 1)['googleCalendarId']

    print(f"Club calendar: {CLUBNAME} ({calendarId})")
    eventsByGame = fetchEventsByGame(service, calendarId)
    savedEventIds = loadSavedEventIds()

    toSave = {}
    toDelete = []
    for gameId, events in sorted(eventsByGame.items()):
        if len(events) < 2:
            continue
        if gameId not in savedEventIds:
            print(f"SKIPPED {gameId}: {len(events)} events, but the game is not in the database")
            continue

        # Keep the event the database points to, otherwise the most recently updated one
        keep = next((event for event in events if event['id'] == savedEventIds[gameId]), None)
        if keep is None:
            keep = max(events, key=lambda event: event.get('updated', ''))
            toSave[gameId] = keep['id']

        duplicates = [event for event in events if event['id'] != keep['id']]
        toDelete.extend(duplicates)
        start = keep['start'].get('dateTime', keep['start'].get('date'))
        print(f"{gameId}: {len(events)} events, deleting {len(duplicates)} | {start} | {keep.get('summary')}")

    if not toDelete:
        print("No duplicates to delete.")
        return

    print(f"\n{len(toDelete)} events will be deleted. One event per game is kept.")
    if input("Type 'yes' to confirm: ").strip().lower() != 'yes':
        print("Operation cancelled. Nothing was changed.")
        return

    for gameId, eventId in toSave.items():
        updateGameDB(gameId, 'clubCalendarEventId', eventId)

    deleted = 0
    for event in toDelete:
        if deleteEvent(service, calendarId, event):
            deleted += 1
            if deleted % 25 == 0:
                print(f"{deleted}/{len(toDelete)} deleted")

    logMessage = f"Deleted {deleted} of {len(toDelete)} duplicate events."
    print(logMessage)
    logging.info(logMessage)


def fetchEventsByGame(service, calendarId):
    eventsByGame = {}
    pageToken = None
    while True:
        result = service.events().list(calendarId=calendarId, maxResults=2500, singleEvents=True, pageToken=pageToken).execute(num_retries=RETRIES)
        for event in result.get('items', []):
            description = (event.get('description') or '').strip()
            # Events without a game number are never touched
            if description.startswith(DESCRIPTIONPREFIX):
                eventsByGame.setdefault(description[len(DESCRIPTIONPREFIX):], []).append(event)
        pageToken = result.get('nextPageToken')
        if not pageToken:
            return eventsByGame


def loadSavedEventIds():
    conn = sqlite3.connect(GAMEDBPATH)
    try:
        return dict(conn.execute('SELECT id, clubCalendarEventId FROM game'))
    finally:
        conn.close()


def deleteEvent(service, calendarId, event):
    try:
        service.events().delete(calendarId=calendarId, eventId=event['id']).execute(num_retries=RETRIES)
    except HttpError as error:
        # 404 and 410: the event is already gone
        if error.resp.status not in (404, 410):
            logMessage = f"Could not delete event {event['id']} ({event.get('description')}): {error}"
            print(logMessage)
            logging.error(logMessage)
            return False
    return True


if __name__ == "__main__":
    main()
