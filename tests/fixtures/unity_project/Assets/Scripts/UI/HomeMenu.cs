// Our own fixture for tests/test_testgen.py (not game code).
using UnityEngine;
using UnityEngine.UI;

public class HomeMenu : MonoBehaviour
{
    [SerializeField] private Button _playButton;
    [SerializeField] private Button m_settingsBtn;
    public Button shopButton;
    // [SerializeField] private Button _commentedOutButton;

    void Awake()
    {
        _playButton.onClick.AddListener(OnPlay);
        m_settingsBtn.onClick.AddListener(() => settingsPanel.SetActive(true));
        shopButton.onClick.AddListener(OpenShop);
        Debug.Log("GameEvents.NotAnEvent inside a string");
    }

    void OnPlay() { GameEvents.LevelStarted?.Invoke(); }
    void OpenShop() { GameEvents.ShopOpened?.Invoke(); }
    public GameObject settingsPanel;
}
