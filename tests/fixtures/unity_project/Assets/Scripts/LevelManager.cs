// Our own fixture for tests/test_testgen.py (not game code).
using UnityEngine;
using UnityEngine.EventSystems;

public class LevelManager : MonoBehaviour
{
    private int _moveCount = 20;
    public static int CurrentLevel;
    private string _levelName;

    public void OnSwap() { _moveCount--; GameEvents.MoveMade?.Invoke(); if (_moveCount == 0) GameEvents.LevelLost?.Invoke(); }
}

public class TileView : MonoBehaviour, IPointerClickHandler
{
    public void OnPointerClick(PointerEventData e) { }
}
